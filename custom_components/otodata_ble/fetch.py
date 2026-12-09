"""Asks the monitor for a fresh reading over a Bluetooth connection.

Otodata's Nee-Vo Tech app gets a reading like this:

1. Connect. No pairing or password is involved.
2. Write ``@read\\r\\n`` to the Otodata UART RX characteristic (or the Nordic
   UART one on some units).
3. Wait, then scan: the monitor takes a measurement and advertises it as an
   ``OTOTELE`` packet with the level in hundredths of a percent.

The reading comes back as an advertisement, which the passive side of this
integration already decodes. While connected, every readable characteristic
is read and every notification is recorded, so any data the monitor exposes
over GATT ends up in the packet log. Firmware update (DFU) services are never
touched, and ``@read`` is the only command sent.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from bleak import BleakClient
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.exc import BleakError
from bleak_retry_connector import (
    BleakClientWithServiceCache,
    BleakNotFoundError,
    establish_connection,
)
from homeassistant.components.bluetooth import async_ble_device_from_address
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .device import OtodataDevice
from .packetlog import PacketLog

_LOGGER = logging.getLogger(__name__)

READ_COMMAND = b"@read\r\n"

OTODATA_UART_SERVICE = "38480101-b573-4296-b290-81a6e636605a"
OTODATA_UART_RX = "38480102-b573-4296-b290-81a6e636605a"
OTODATA_UART_TX = "38480103-b573-4296-b290-81a6e636605a"
NORDIC_UART_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NORDIC_UART_RX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
NORDIC_UART_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
DTA_SERVICE = "f5304e95-69aa-4783-a7c2-192df9bddb6a"

# Firmware update services: never read, subscribed to or written.
DFU_SERVICES = {
    "7f311ea3-ca6a-455d-9522-2c9a43481b5d",
    "00001ea3-0000-1000-8000-00805f9b34fb",
    "0000fe59-0000-1000-8000-00805f9b34fb",
}

DEVICE_INFORMATION = {
    "00002a29-0000-1000-8000-00805f9b34fb": "gatt_manufacturer",
    "00002a24-0000-1000-8000-00805f9b34fb": "gatt_model",
    "00002a25-0000-1000-8000-00805f9b34fb": "gatt_serial",
    "00002a27-0000-1000-8000-00805f9b34fb": "gatt_hardware_revision",
    "00002a26-0000-1000-8000-00805f9b34fb": "gatt_firmware_revision",
    "00002a28-0000-1000-8000-00805f9b34fb": "gatt_software_revision",
    "00002a00-0000-1000-8000-00805f9b34fb": "gatt_device_name",
}

# Read first, in the order the Nee-Vo Tech app reads them after connecting.
APP_READ_ORDER = (
    "00002a25-0000-1000-8000-00805f9b34fb",
    "00002a26-0000-1000-8000-00805f9b34fb",
    "00002a24-0000-1000-8000-00805f9b34fb",
    "00002a27-0000-1000-8000-00805f9b34fb",
)

NO_CHANNEL = "none"

FETCH_INTERVAL = timedelta(hours=24)
CHECK_INTERVAL = timedelta(hours=1)
FIRST_CHECK_DELAY = 600  # seconds after setup
CONNECT_TIMEOUT = 90  # seconds for connect, reads and the command
LISTEN_SECONDS = 10.0  # the app waits 10 s after writing the command
TELEMETRY_WAIT = 300.0  # the app scans for up to 300 s afterwards

STORAGE_VERSION = 1


def _text(value: bytes) -> str | None:
    """Return the value as text if it is printable."""
    try:
        text = value.decode("utf-8").rstrip("\x00").strip()
    except UnicodeDecodeError:
        return None
    return text if text and text.isprintable() else None


@dataclass
class SessionResult:
    """What one connection found."""

    services: list[dict[str, Any]] = field(default_factory=list)
    values: dict[str, str] = field(default_factory=dict)
    notifications: list[str] = field(default_factory=list)
    command_channel: str = NO_CHANNEL
    command_sent: bool = False
    reads_done: int = 0
    reads_planned: int = 0
    link_lost: bool = False


class OtodataFetcher:
    """Runs on-demand and daily reading requests for one monitor."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device: OtodataDevice,
        packet_log: PacketLog,
        push: Callable[[dict[str, Any]], None],
    ) -> None:
        """Initialize."""
        self._hass = hass
        self._entry = entry
        self._device = device
        self._log = packet_log
        self._push = push
        self._lock = asyncio.Lock()
        self._store: Store[dict[str, str]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self.last_attempt: datetime | None = None
        self.last_session: dict[str, Any] | None = None
        # Command channel found on the last connection, None if never connected
        self.command_channel: str | None = None

    @property
    def running(self) -> bool:
        """Return True while a fetch is in progress."""
        return self._lock.locked()

    async def async_load(self) -> None:
        """Restore the time of the last attempt."""
        data = await self._store.async_load() or {}
        self.command_channel = data.get("command_channel")
        if (stamp := data.get("last_attempt")) and (when := dt_util.parse_datetime(stamp)):
            self.last_attempt = when
            self._push({"last_fetch": when})

    async def _save(self) -> None:
        data: dict[str, str] = {}
        if self.last_attempt:
            data["last_attempt"] = self.last_attempt.isoformat()
        if self.command_channel:
            data["command_channel"] = self.command_channel
        await self._store.async_save(data)

    @callback
    def async_start_schedule(self) -> CALLBACK_TYPE:
        """Check hourly whether a daily fetch is due."""

        @callback
        def _check(_now: object = None) -> None:
            if self.running:
                return
            if self.last_attempt and dt_util.utcnow() - self.last_attempt < FETCH_INTERVAL:
                return
            if self.command_channel == NO_CHANNEL:
                # Connecting cannot get a reading from this monitor; don't wake it
                # daily for nothing. The button still works.
                _LOGGER.debug("%s: daily fetch skipped, no command channel", self._device.address)
                return
            self.async_request("daily schedule")

        cancel_first = async_call_later(self._hass, FIRST_CHECK_DELAY, _check)
        cancel_interval = async_track_time_interval(
            self._hass, _check, CHECK_INTERVAL, name="otodata_ble daily fetch"
        )

        @callback
        def _cancel() -> None:
            cancel_first()
            cancel_interval()

        return _cancel

    @callback
    def async_request(self, reason: str) -> bool:
        """Start a fetch in the background. Returns False if one is running."""
        if self.running:
            _LOGGER.info("%s: a fetch is already running", self._device.address)
            return False
        self._entry.async_create_background_task(
            self._hass, self.async_fetch(reason), f"otodata_ble fetch {self._device.address}"
        )
        return True

    async def async_fetch(self, reason: str) -> None:
        """Connect, record everything, ask for a reading and wait for it."""
        if self._lock.locked():
            return
        async with self._lock:
            await self._fetch(reason)

    def _status(self, status: str, **extra: Any) -> None:
        _LOGGER.info("%s: fetch: %s", self._device.address, status)
        self._push({"fetch_status": status[:255], **extra})

    async def _fetch(self, reason: str) -> None:
        address = self._device.address
        started = dt_util.utcnow()
        self.last_attempt = started
        await self._save()
        self._log.async_write("fetch_start", reason=reason)
        self._status(f"connecting ({reason})", last_fetch=started)

        ble_device = async_ble_device_from_address(self._hass, address, connectable=True)
        if ble_device is None:
            self._log.async_write("fetch_end", result="no connectable adapter")
            self._status(
                "failed: no Bluetooth adapter or proxy that allows connections can hear the monitor"
            )
            return

        waiter = self._device.expect_telemetry()
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT):
                client = await establish_connection(
                    BleakClientWithServiceCache,
                    ble_device,
                    f"Otodata {address}",
                    max_attempts=3,
                    ble_device_callback=lambda: async_ble_device_from_address(
                        self._hass, address, connectable=True
                    )
                    or ble_device,
                )
                try:
                    session = await self._session(client)
                finally:
                    await client.disconnect()
        except (BleakError, BleakNotFoundError, TimeoutError) as err:
            self._device.cancel_telemetry(waiter)
            message = str(err) or type(err).__name__
            self._log.async_write("fetch_end", result="connection failed", error=message)
            self._status(f"failed: connection error: {message}")
            return

        self.last_session = {
            "time": started.isoformat(),
            "services": session.services,
            "notifications": session.notifications,
            "command_channel": session.command_channel,
            "reads": f"{session.reads_done}/{session.reads_planned}",
            "link_lost": session.link_lost,
        }
        self.command_channel = session.command_channel
        await self._save()
        self._push({**session.values, "command_channel": session.command_channel})
        lost = (
            f"; connection lost after {session.reads_done} of {session.reads_planned} reads"
            if session.link_lost
            else ""
        )
        if session.command_channel == NO_CHANNEL:
            self._device.cancel_telemetry(waiter)
            self._log.async_write(
                "fetch_end", result="no command characteristic", link_lost=session.link_lost
            )
            self._status(
                "connected, but the monitor has no command characteristic, "
                f"so it cannot be asked for a reading; daily fetch disabled{lost}"
            )
            return
        if not session.command_sent:
            self._device.cancel_telemetry(waiter)
            self._log.async_write("fetch_end", result="command write failed")
            self._status(f"failed: could not write the read command ({session.command_channel})")
            return

        self._status(f"command sent, waiting for the telemetry advertisement{lost}")
        try:
            async with asyncio.timeout(TELEMETRY_WAIT):
                reading = await waiter
        except TimeoutError:
            self._device.cancel_telemetry(waiter)
            self._log.async_write("fetch_end", result="no telemetry")
            self._status(
                f"no telemetry advertisement within {int(TELEMETRY_WAIT)} s of the command"
            )
            return
        self._log.async_write(
            "fetch_end", result="ok", level=reading.level_precise, payload=reading.payload_hex
        )
        self._status("ok", last_fetch_reading=dt_util.utcnow())

    async def _session(self, client: BleakClient) -> SessionResult:
        """Record the GATT profile, send the read command, read everything readable.

        The service list is complete before anything else happens, so the command
        channel is known even if the weak link drops part way through.
        """
        address = self._device.address
        result = SessionResult()
        chars: dict[str, BleakGATTCharacteristic] = {}
        infos: dict[int, dict[str, Any]] = {}
        service_of: dict[int, str] = {}
        readable: list[BleakGATTCharacteristic] = []
        notify: list[BleakGATTCharacteristic] = []

        for service in client.services:
            service_uuid = service.uuid.lower()
            dfu = service_uuid in DFU_SERVICES
            entry: dict[str, Any] = {
                "uuid": service_uuid,
                "handle": service.handle,
                "description": service.description,
                "characteristics": [],
            }
            for char in service.characteristics:
                uuid = char.uuid.lower()
                info: dict[str, Any] = {
                    "uuid": uuid,
                    "handle": char.handle,
                    "description": char.description,
                    "properties": list(char.properties),
                    "descriptors": [d.uuid for d in char.descriptors],
                }
                infos[char.handle] = info
                service_of[char.handle] = service_uuid
                if not dfu:
                    chars.setdefault(uuid, char)
                    if "read" in char.properties:
                        readable.append(char)
                    if "notify" in char.properties or "indicate" in char.properties:
                        notify.append(char)
                entry["characteristics"].append(info)
            result.services.append(entry)

        if OTODATA_UART_RX in chars:
            result.command_channel = "Otodata UART"
        elif NORDIC_UART_RX in chars:
            result.command_channel = "Nordic UART"
        if any(s["uuid"] == DTA_SERVICE for s in result.services):
            _LOGGER.warning(
                "%s: the monitor has Otodata's encrypted record service (DTA); "
                "its records are not decoded yet, but the profile is in the packet log",
                address,
            )

        def _connected() -> bool:
            if client.is_connected:
                return True
            result.link_lost = True
            return False

        def _on_notify(char: BleakGATTCharacteristic, data: bytearray) -> None:
            value = bytes(data)
            text = _text(value)
            result.notifications.append(value.hex())
            self._log.async_write("gatt_notify", uuid=char.uuid.lower(), value=value.hex(), text=text)
            _LOGGER.info("%s: notification from %s: %s %r", address, char.uuid, value.hex(), text)

        subscribed: list[BleakGATTCharacteristic] = []
        for char in notify:
            if not _connected():
                break
            try:
                await client.start_notify(char, _on_notify)
            except (BleakError, TimeoutError) as err:
                self._log.async_write("gatt_notify_error", uuid=char.uuid.lower(), error=str(err))
            else:
                subscribed.append(char)

        targets: list[BleakGATTCharacteristic] = []
        if result.command_channel == "Otodata UART":
            targets.append(chars[OTODATA_UART_RX])
        elif result.command_channel == "Nordic UART":
            targets.append(chars[NORDIC_UART_RX])
            # The app also writes the command to the Nordic TX characteristic.
            tx = chars.get(NORDIC_UART_TX)
            if tx is not None and ({"write", "write-without-response"} & set(tx.properties)):
                targets.append(tx)

        listen_until = asyncio.get_running_loop().time() + LISTEN_SECONDS
        for char in targets:
            if not _connected():
                break
            response = "write" in char.properties
            try:
                await client.write_gatt_char(char, READ_COMMAND, response=response)
            except (BleakError, TimeoutError) as err:
                self._log.async_write("gatt_write_error", uuid=char.uuid.lower(), error=str(err))
                _LOGGER.warning("%s: writing the read command failed: %s", address, err)
            else:
                result.command_sent = True
                self._log.async_write(
                    "gatt_write", uuid=char.uuid.lower(), value=READ_COMMAND.hex(), response=response
                )

        # The app's Device Information reads first, then everything else.
        rank = {uuid: i for i, uuid in enumerate(APP_READ_ORDER)}
        readable.sort(key=lambda c: rank.get(c.uuid.lower(), len(rank)))
        result.reads_planned = len(readable)
        for char in readable:
            if not _connected():
                break
            uuid = char.uuid.lower()
            info = infos[char.handle]
            try:
                value = bytes(await client.read_gatt_char(char))
            except (BleakError, TimeoutError) as err:
                info["error"] = str(err)
                if not _connected():
                    info["error"] = f"connection lost ({err})"
                    break
                continue
            result.reads_done += 1
            text = _text(value)
            info["value"] = value.hex()
            info["text"] = text
            self._log.async_write(
                "gatt_read", service=service_of[char.handle], uuid=uuid, value=value.hex(), text=text
            )
            if uuid in DEVICE_INFORMATION and text:
                result.values[DEVICE_INFORMATION[uuid]] = text[:255]

        self._log.async_write(
            "gatt_profile",
            services=result.services,
            reads=f"{result.reads_done}/{result.reads_planned}",
            link_lost=result.link_lost,
        )
        _LOGGER.info(
            "%s: GATT profile (%s of %s reads%s): %s",
            address,
            result.reads_done,
            result.reads_planned,
            ", connection lost" if result.link_lost else "",
            result.services,
        )

        if result.command_sent and _connected():
            remaining = listen_until - asyncio.get_running_loop().time()
            if remaining > 0:
                await asyncio.sleep(remaining)
        for char in subscribed:
            if not client.is_connected:
                break
            try:
                await client.stop_notify(char)
            except (BleakError, TimeoutError):
                pass
        return result
