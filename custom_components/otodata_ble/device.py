"""Turns Bluetooth advertisements into sensor updates for one monitor."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.components.bluetooth.passive_update_processor import (
    PassiveBluetoothDataUpdate,
    PassiveBluetoothEntityKey,
)
from homeassistant.helpers.device_registry import DeviceInfo

from .const import MANUFACTURER
from .parser import (
    OTODATA_MANUFACTURER_ID,
    PACKET_INFO,
    PACKET_STATUS,
    PACKET_TELEMETRY,
    OtodataReading,
    packet_type,
    parse_advertisement,
    parse_advertisement_data_raw,
)

if TYPE_CHECKING:
    from .packetlog import PacketLog

_LOGGER = logging.getLogger(__name__)

PACKET_KEYS = {
    PACKET_INFO: "info_packet",
    PACKET_TELEMETRY: "telemetry_packet",
    PACKET_STATUS: "status_packet",
}
OTHER_PACKET_KEY = "other_packet"

KNOWN_STATUS_NAMES = {"unit sleeping"}

# Decoded binary fields that become sensors (same key as the sensor)
FIELD_SENSORS = (
    # OTOTELE
    "battery_voltage",
    "device_temperature",
    "trouble_status",
    "acquisition_mode",
    "sensor_id",
    "tank_table",
    "report_index",
    "value_type",
    "value_raw",
    "extra_value_type",
    "extra_value_raw",
    "raw_capacitance_pf",
    # OTOSTAT
    "network_signal",
    "network_technology",
    "network_error",
    "registration_status",
    "network_last_attempt",
    "network_last_success",
    # OTO3281
    "family",
    "model_id",
    "supported",
    "processor_type",
    "tx_power",
)


def binary_signature(service_info: BluetoothServiceInfoBleak) -> str:
    """Return every binary field the monitor advertises, as stable text.

    Built from Home Assistant's merged view, so it holds the latest value of each
    field and only changes when the monitor sends something new.
    """
    parts = [
        f"m{company}:{data.hex()}"
        for company, data in sorted(service_info.manufacturer_data.items())
    ]
    parts += [
        f"s{uuid[4:8] if uuid.endswith('-0000-1000-8000-00805f9b34fb') else uuid}:{data.hex()}"
        for uuid, data in sorted(service_info.service_data.items())
    ]
    parts += [f"u{uuid}" for uuid in sorted(service_info.service_uuids)]
    return " ".join(parts)


def _key(key: str) -> PassiveBluetoothEntityKey:
    return PassiveBluetoothEntityKey(key, None)


class OtodataDevice:
    """State kept across advertisements for one monitor."""

    def __init__(self, address: str, packet_log: PacketLog | None = None) -> None:
        """Initialize."""
        self.address = address
        self.model: str | None = None
        self.serial: int | None = None
        self.sw_version: str | None = None
        self.hw_version: str | None = None
        self.packet_log = packet_log
        self.latest_fields: dict[str, dict[str, Any]] = {}
        self._seen_types: set[str] = set()
        self._binary_data: str | None = None
        self._telemetry_waiters: list[asyncio.Future[OtodataReading]] = []

    def device_info(self, **extra: Any) -> DeviceInfo:
        """Return the device info known so far, plus any extra fields."""
        info: dict[str, Any] = {
            "manufacturer": MANUFACTURER,
            "name": f"{MANUFACTURER} tank monitor",
        }
        if self.model:
            info["model"] = self.model
        if self.serial is not None:
            info["serial_number"] = str(self.serial)
        if self.sw_version:
            info["sw_version"] = self.sw_version
        if self.hw_version:
            info["hw_version"] = self.hw_version
        info.update(extra)
        # One call: DeviceInfo is a TypedDict before HA 2026.11 and a dataclass after.
        return DeviceInfo(**info)

    def expect_telemetry(self) -> asyncio.Future[OtodataReading]:
        """Return a future resolved by the next telemetry advertisement."""
        future: asyncio.Future[OtodataReading] = asyncio.get_running_loop().create_future()
        self._telemetry_waiters.append(future)
        return future

    def cancel_telemetry(self, future: asyncio.Future[OtodataReading]) -> None:
        """Stop waiting for telemetry."""
        if future in self._telemetry_waiters:
            self._telemetry_waiters.remove(future)
        future.cancel()

    def build_update(self, values: dict[str, Any]) -> PassiveBluetoothDataUpdate[Any]:
        """Return a data update for the given sensor values."""
        # Imported here so tests can patch the description table.
        from .sensor import SENSOR_DESCRIPTIONS

        values = {k: v for k, v in values.items() if k in SENSOR_DESCRIPTIONS}
        return PassiveBluetoothDataUpdate(
            devices={None: self.device_info()},
            entity_descriptions={_key(key): SENSOR_DESCRIPTIONS[key] for key in values},
            entity_data={_key(key): value for key, value in values.items()},
        )

    def update(self, service_info: BluetoothServiceInfoBleak) -> PassiveBluetoothDataUpdate[Any]:
        """Decode an advertisement into a data update."""
        reading = parse_advertisement(
            service_info.manufacturer_data,
            getattr(service_info, "raw", None),
            service_info.name,
        )
        self._log(service_info, reading)

        if reading.model:
            self.model = reading.model
        serial = reading.serial if reading.serial is not None else reading.name_serial
        if serial is not None:
            self.serial = serial
        fields = reading.fields
        is_info = reading.packet_type == PACKET_INFO and "app_version" in fields
        if is_info:
            self.sw_version = f"{fields['app_version']}.{fields['app_build']}"
            self.hw_version = (
                f"{fields['hardware_code']:#04x} rev {fields['hardware_revision']:#04x}"
            )
        if reading.packet_type:
            self.latest_fields[reading.packet_type] = dict(fields)

        values: dict[str, Any] = {"rssi": service_info.rssi}
        if reading.level_name is not None:
            values["tank_level"] = reading.level_name
        if reading.level_precise is not None:
            values["tank_level_precise"] = reading.level_precise
        if reading.cell_signal is not None:
            values["cell_signal"] = reading.cell_signal
        if reading.carrier is not None:
            values["carrier"] = reading.carrier
        if reading.name is not None:
            values["advertised_name"] = reading.name[:255]
        for key in FIELD_SENSORS:
            if key in fields:
                values[key] = fields[key]
        if "network_mcc" in fields:
            values["network_operator"] = f"{fields['network_mcc']}-{fields['network_mnc']}"
        if is_info:
            values["firmware"] = f"app {fields['app_version']} build {fields['app_build']}"
            values["hardware"] = self.hw_version
            if "bootloader_version" in fields:
                values["bootloader"] = (
                    f"{fields['bootloader_version']} build {fields['bootloader_build']}"
                )

        binary = binary_signature(service_info)
        if binary:
            values["binary_data"] = binary[:255]
            if self._binary_data is not None and binary != self._binary_data:
                _LOGGER.warning(
                    "%s: advertised binary data changed from %s to %s",
                    self.address,
                    self._binary_data,
                    binary,
                )
            self._binary_data = binary
        if reading.status_text is not None and reading.status_text not in KNOWN_STATUS_NAMES:
            _LOGGER.warning("%s: unrecognised name %r", self.address, reading.status_text)
        if reading.packet_type is not None and reading.payload_hex is not None:
            key = PACKET_KEYS.get(reading.packet_type, OTHER_PACKET_KEY)
            values[key] = reading.payload_hex[:255]

        if reading.packet_type == PACKET_TELEMETRY and self._telemetry_waiters:
            waiters, self._telemetry_waiters = self._telemetry_waiters, []
            for future in waiters:
                if not future.done():
                    future.set_result(reading)

        return self.build_update(values)

    def _log(self, service_info: BluetoothServiceInfoBleak, reading: OtodataReading) -> None:
        if reading.packet_type and reading.packet_type not in self._seen_types:
            self._seen_types.add(reading.packet_type)
            # The info packet is routine; anything else is worth noticing.
            _LOGGER.log(
                logging.INFO if reading.packet_type == PACKET_INFO else logging.WARNING,
                "%s: first %s packet this run: %s decoded %s",
                self.address,
                reading.packet_type,
                reading.payload_hex,
                reading.fields,
            )
        raw = getattr(service_info, "raw", None)
        # Each distinct packet in full, so unknown data can be worked out later.
        if raw and (self.packet_log is None or self.packet_log.is_new(raw)):
            _LOGGER.info(
                "%s: new packet via %s rssi=%s raw=%s",
                self.address,
                service_info.source,
                service_info.rssi,
                raw.hex(),
            )
            if self.packet_log is not None:
                # Describe this packet only, not Home Assistant's merged view.
                payload = parse_advertisement_data_raw(raw).get(OTODATA_MANUFACTURER_ID)
                own_type = packet_type(payload) if payload else None
                self.packet_log.async_write(
                    "advertisement",
                    source=service_info.source,
                    rssi=service_info.rssi,
                    raw=raw.hex(),
                    packet_type=own_type,
                    name=reading.name,
                    fields=reading.fields if own_type else None,
                )
        if _LOGGER.isEnabledFor(logging.DEBUG):
            _LOGGER.debug(
                "%s rssi=%s source=%s name=%r payload=%s raw=%s",
                self.address,
                service_info.rssi,
                service_info.source,
                reading.name,
                reading.payload_hex,
                raw.hex() if raw else None,
            )
