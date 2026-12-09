"""Turns Bluetooth advertisements into sensor updates for one monitor."""

from __future__ import annotations

import logging

from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.components.bluetooth.passive_update_processor import (
    PassiveBluetoothDataUpdate,
    PassiveBluetoothEntityKey,
)
from homeassistant.helpers.device_registry import DeviceInfo

from .const import MANUFACTURER
from .parser import (
    PACKET_INFO,
    PACKET_STATUS,
    PACKET_TELEMETRY,
    OtodataReading,
    parse_advertisement,
)

_LOGGER = logging.getLogger(__name__)

PACKET_KEYS = {
    PACKET_INFO: "info_packet",
    PACKET_TELEMETRY: "telemetry_packet",
    PACKET_STATUS: "status_packet",
}
OTHER_PACKET_KEY = "other_packet"


KNOWN_STATUS_NAMES = {"unit sleeping"}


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

    def __init__(self, address: str) -> None:
        """Initialize."""
        self.address = address
        self.model: str | None = None
        self.serial: int | None = None
        self._seen_types: set[str] = set()
        self._seen_raw: set[bytes] = set()
        self._binary_data: str | None = None

    def device_info(self) -> DeviceInfo:
        """Return the device info known so far."""
        if self.model and self.serial is not None:
            return DeviceInfo(
                manufacturer=MANUFACTURER,
                name=f"{MANUFACTURER} tank monitor",
                model=self.model,
                serial_number=str(self.serial),
            )
        if self.model:
            return DeviceInfo(
                manufacturer=MANUFACTURER,
                name=f"{MANUFACTURER} tank monitor",
                model=self.model,
            )
        if self.serial is not None:
            return DeviceInfo(
                manufacturer=MANUFACTURER,
                name=f"{MANUFACTURER} tank monitor",
                serial_number=str(self.serial),
            )
        return DeviceInfo(manufacturer=MANUFACTURER, name=f"{MANUFACTURER} tank monitor")

    def update(
        self, service_info: BluetoothServiceInfoBleak
    ) -> PassiveBluetoothDataUpdate[float | int | str | None]:
        """Decode an advertisement into a data update."""
        # Imported here so tests can patch the description table.
        from .sensor import SENSOR_DESCRIPTIONS  # noqa: PLC0415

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

        values: dict[str, float | int | str | None] = {
            "rssi": service_info.rssi,
        }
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

        return PassiveBluetoothDataUpdate(
            devices={None: self.device_info()},
            entity_descriptions={
                _key(key): SENSOR_DESCRIPTIONS[key] for key in values
            },
            entity_data={_key(key): value for key, value in values.items()},
        )

    def _log(self, service_info: BluetoothServiceInfoBleak, reading: OtodataReading) -> None:
        if reading.packet_type and reading.packet_type not in self._seen_types:
            self._seen_types.add(reading.packet_type)
            _LOGGER.info(
                "%s: first %s packet: %s",
                self.address,
                reading.packet_type,
                reading.payload_hex,
            )
        raw = getattr(service_info, "raw", None)
        # Each distinct packet once, so the format can be worked out from the log.
        if raw and raw not in self._seen_raw and len(self._seen_raw) < 500:
            self._seen_raw.add(raw)
            _LOGGER.info(
                "%s: new packet via %s rssi=%s raw=%s",
                self.address,
                service_info.source,
                service_info.rssi,
                raw.hex(),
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
