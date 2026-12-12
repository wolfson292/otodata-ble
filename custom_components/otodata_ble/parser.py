"""Decoder for Otodata tank monitor Bluetooth advertisements.

Pure Python with no Home Assistant imports, so it can be unit tested on its own.

An Otodata monitor (e.g. the cellular TM6030) sends two kinds of data:

* Manufacturer specific data for company ID 0x03B1 (945). The payload starts with
  a 7 character ASCII packet type: ``OTO3281`` (device info), ``OTOTELE``
  (telemetry, tank level in hundredths of a percent) or ``OTOSTAT`` (network
  status). The layouts below come from Otodata's Nee-Vo Tech app.
* A local name, sent only in the scan response, that rotates between
  ``level: 68 % horiz``, ``AT&T         R1|-75`` (carrier, cell signal in dBm)
  and ``TM6030 20152626`` (model and serial).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

OTODATA_MANUFACTURER_ID = 0x03B1

PACKET_INFO = "OTO3281"
PACKET_TELEMETRY = "OTOTELE"
PACKET_STATUS = "OTOSTAT"
PACKET_ALERT = "OTOALRT"
PACKET_TYPE_LENGTH = 7

_AD_TYPE_SHORT_NAME = 0x08
_AD_TYPE_COMPLETE_NAME = 0x09

_HEADER = PACKET_TYPE_LENGTH
_INVALID_U24 = 0xFFFFFF

TELEMETRY_TYPE_DISTANCE = 1
TELEMETRY_TYPE_ACQUISITION = 2
STATUS_TYPE_NETWORK = 1
VALUE_TYPE_PERCENTAGE = 0

TROUBLE_STATUS = {
    0: "none",
    1: "sensor overload",
    2: "value under specs",
    3: "value over specs",
    4: "sensor unreadable",
    5: "sensor accuracy",
    6: "invalid configuration",
    7: "incompatible sensor",
    8: "supervision",
    9: "invalid sensor value",
    10: "warehouse detected",
    11: "demo mode",
    255: "unknown",
}

VALUE_TYPES = {
    0: "percentage",
    1: "distance",
    2: "quantity",
    3: "temperature",
    4: "time",
    5: "weight",
    6: "area",
    7: "volume",
    8: "pressure",
    9: "angle",
    10: "energy",
    11: "voltage",
    12: "current",
    13: "frequency",
    14: "speed",
    15: "acceleration",
    16: "bit position",
    17: "OEM data mux temp",
    18: "OEM data",
    19: "raw capacitance",
    20: "range",
    21: "production dongle",
    255: "unknown",
}

ACQUISITION_MODES = {
    0: "disabled",
    1: "analog hall",
    2: "BLE hub static",
    3: "current loop",
    4: "analog temperature",
    5: "digital temperature",
    6: "digital hall",
    7: "door",
    8: "lidar UART",
    9: "analog voltage",
    10: "pulse count",
    11: "digital ADC",
    12: "digital pin",
    13: "lidar I2C",
    14: "interceptor",
    15: "Rotarex",
    16: "digital ultrasonic",
    17: "digital pressure",
    18: "BLE hub dynamic",
    19: "production dongle",
    20: "analog bit position",
    255: "unknown",
}

TANK_TABLES = {0: "horizontal", 1: "vertical"}

REGISTRATION_STATUS = {
    0: "abort",
    1: "registered, home",
    2: "searching",
    3: "denied",
    4: "unknown",
    5: "registered, roaming",
}

NETWORK_ERRORS = {0: "none", 1: "attach fail", 2: "unacknowledged", 255: "unknown"}

SUPPORTED_FLAGS = {1: "satellite", 2: "record", 4: "BLE only", 8: "A2C"}

_LEVEL_NAME_RE = re.compile(r"^level:\s*(\d+(?:\.\d+)?)\s*%\s*(\S+)?", re.IGNORECASE)
_CELL_NAME_RE = re.compile(r"^(?P<carrier>.*?)\s+(?P<reg>[A-Z]\d+)\|(?P<dbm>-?\d+)\s*$")
_MODEL_NAME_RE = re.compile(r"^(?P<model>TM\d+)\s+(?P<serial>\d+)\s*$")


@dataclass
class OtodataReading:
    """Everything decoded from one advertisement. Fields are None if absent."""

    packet_type: str | None = None
    payload_hex: str | None = None
    name: str | None = None
    # From the manufacturer data payload
    serial: int | None = None
    level_precise: float | None = None
    # From the local name
    level_name: float | None = None
    orientation: str | None = None
    carrier: str | None = None
    cell_registration: str | None = None
    cell_signal: int | None = None
    model: str | None = None
    name_serial: int | None = None
    status_text: str | None = None
    # Every decoded binary field, keyed by name, for sensors and the packet log
    fields: dict[str, object] = field(default_factory=dict)


def local_name_from_raw(raw: bytes | None) -> str | None:
    """Return the local name in raw advertisement bytes, or None.

    The raw bytes are the advertisement followed by the scan response, as a
    sequence of [length][type][data] structures. Home Assistant keeps the
    longest name it has seen for a device, so a monitor that rotates names of
    different lengths only shows its current name here.
    """
    if not raw:
        return None
    name: str | None = None
    i = 0
    length = len(raw)
    while i < length:
        ad_len = raw[i]
        if ad_len == 0:
            break
        end = i + 1 + ad_len
        if end > length:
            break
        ad_type = raw[i + 1]
        if ad_type in (_AD_TYPE_COMPLETE_NAME, _AD_TYPE_SHORT_NAME):
            text = raw[i + 2 : end].decode("utf-8", errors="replace").rstrip("\x00")
            if ad_type == _AD_TYPE_COMPLETE_NAME or name is None:
                name = text
        i = end
    return name


def parse_advertisement_data_raw(raw: bytes) -> dict[int, bytes]:
    """Return the manufacturer data in raw advertisement bytes."""
    result: dict[int, bytes] = {}
    i = 0
    while i < len(raw):
        ad_len = raw[i]
        if ad_len == 0 or i + 1 + ad_len > len(raw):
            break
        if raw[i + 1] == 0xFF and ad_len >= 3:
            company = int.from_bytes(raw[i + 2 : i + 4], "little")
            result[company] = raw[i + 4 : i + 1 + ad_len]
        i += 1 + ad_len
    return result


def packet_type(payload: bytes) -> str | None:
    """Return the payload's 7 character packet type, or None."""
    head = payload[:PACKET_TYPE_LENGTH]
    if len(head) < PACKET_TYPE_LENGTH or not head.startswith(b"OTO"):
        return None
    try:
        return head.decode("ascii")
    except UnicodeDecodeError:
        return None


def _u(data: bytes, start: int, end: int) -> int:
    return int.from_bytes(data[start:end], "little")


def _s8(value: int) -> int:
    return value - 256 if value > 127 else value


def _battery(value: int) -> float:
    return round(value * 0.064, 3)


def _temperature(value: int) -> float:
    return value * 0.5 - 40.0


def _lookup(table: dict[int, str], value: int) -> str:
    return table.get(value, f"code {value}")


def _parse_info(data: bytes, reading: OtodataReading) -> None:
    """OTO3281: identity and firmware."""
    if len(data) < 9:
        return
    f = reading.fields
    reading.serial = _u(data, 0, 4)
    f["serial"] = reading.serial
    f["family"] = data[4]
    f["hardware_code"] = data[5]
    f["hardware_revision"] = data[6]
    f["app_version"] = data[7]
    f["app_build"] = data[8]
    if len(data) >= 14:
        f["tx_power"] = _s8(data[9])
        f["bootloader_version"] = data[10]
        f["bootloader_build"] = data[11]
        f["model_id"] = _u(data, 12, 14)
    if len(data) >= 15:
        flags = data[14]
        f["supported_flags"] = flags
        f["supported"] = ", ".join(
            name for bit, name in SUPPORTED_FLAGS.items() if flags & bit
        ) or "none"
    if len(data) >= 16:
        f["processor_type"] = data[15]


def _parse_telemetry(data: bytes, reading: OtodataReading) -> None:
    """OTOTELE: a measurement, with battery and temperature."""
    if not data:
        return
    f = reading.fields
    kind = data[0]
    f["telemetry_type"] = kind
    if kind == TELEMETRY_TYPE_DISTANCE and len(data) >= 9:
        f["battery_voltage"] = _battery(data[1])
        f["device_temperature"] = _temperature(data[2])
        f["trouble_code"] = data[3]
        f["trouble_status"] = _lookup(TROUBLE_STATUS, data[3])
        f["value_type"] = VALUE_TYPES[1]
        f["value_raw"] = _u(data, 5, 9)
        return
    if kind != TELEMETRY_TYPE_ACQUISITION or len(data) < 8:
        return
    value_type = data[1]
    value = _u(data, 2, 5)
    f["value_type_code"] = value_type
    f["value_type"] = _lookup(VALUE_TYPES, value_type)
    f["value_raw"] = value
    f["trouble_code"] = data[5]
    f["trouble_status"] = _lookup(TROUBLE_STATUS, data[5])
    f["battery_voltage"] = _battery(data[6])
    f["device_temperature"] = _temperature(data[7])
    if len(data) >= 12:
        f["acquisition_mode_code"] = data[8]
        f["acquisition_mode"] = _lookup(ACQUISITION_MODES, data[8])
        f["sensor_id"] = data[9]
        f["tank_table_id"] = data[10]
        f["tank_table"] = _lookup(TANK_TABLES, data[10])
        f["report_index"] = data[11]
    if len(data) >= 16:
        f["extra_value_type_code"] = data[12]
        f["extra_value_type"] = _lookup(VALUE_TYPES, data[12])
        extra = _u(data, 13, 16)
        f["extra_value_raw"] = extra
        if data[12] == 19 and extra != _INVALID_U24:
            f["raw_capacitance_pf"] = round(extra / 1000, 2)
    if value_type == VALUE_TYPE_PERCENTAGE and value != _INVALID_U24:
        level = value / 100
        if 0.0 <= level <= 100.0:
            reading.level_precise = level


def _parse_status(data: bytes, reading: OtodataReading) -> None:
    """OTOSTAT: cellular network status."""
    if not data:
        return
    f = reading.fields
    f["status_type"] = data[0]
    if data[0] != STATUS_TYPE_NETWORK or len(data) < 13:
        return
    # Units of 10 s; the app shows them as milliseconds after multiplying by 10000
    f["network_last_attempt"] = _u(data, 1, 3) * 10
    f["network_last_success"] = _u(data, 3, 5) * 10
    code = _u(data, 5, 9)
    f["network_code"] = code
    if code >= 10000:
        text = str(code)
        f["network_mcc"] = text[:3]
        f["network_mnc"] = text[3:]
    f["network_technology"] = data[9]
    f["network_signal"] = _s8(data[10])
    f["network_error_code"] = data[11]
    f["network_error"] = _lookup(NETWORK_ERRORS, data[11])
    f["registration_code"] = data[12]
    f["registration_status"] = _lookup(REGISTRATION_STATUS, data[12])


def parse_payload(payload: bytes, reading: OtodataReading) -> None:
    """Decode a manufacturer data payload (company ID already removed)."""
    ptype = packet_type(payload)
    if ptype is None:
        return
    reading.packet_type = ptype
    reading.payload_hex = payload.hex()
    data = payload[_HEADER:]
    if ptype == PACKET_INFO:
        _parse_info(data, reading)
    elif ptype == PACKET_TELEMETRY:
        _parse_telemetry(data, reading)
    elif ptype == PACKET_STATUS:
        _parse_status(data, reading)


def parse_name(name: str, reading: OtodataReading) -> None:
    """Decode one of the rotating local names."""
    name = name.strip()
    if not name:
        return
    reading.name = name
    if match := _LEVEL_NAME_RE.match(name):
        level = float(match.group(1))
        if 0.0 <= level <= 100.0:
            reading.level_name = level
        reading.orientation = match.group(2)
        return
    if match := _MODEL_NAME_RE.match(name):
        reading.model = match.group("model")
        reading.name_serial = int(match.group("serial"))
        return
    if match := _CELL_NAME_RE.match(name):
        reading.carrier = match.group("carrier").strip() or None
        reading.cell_registration = match.group("reg")
        reading.cell_signal = int(match.group("dbm"))
        return
    # "unit sleeping", "trbl:ACC (12.3)" and anything else we don't know yet
    reading.status_text = name


def parse_advertisement(
    manufacturer_data: dict[int, bytes],
    raw: bytes | None,
    fallback_name: str | None,
) -> OtodataReading:
    """Decode an advertisement into an OtodataReading.

    ``raw`` is preferred for the name, because ``fallback_name`` (the name
    Home Assistant merged across advertisements) can be stale. When there are no
    raw bytes (a local adapter rather than an ESPHome proxy), ``fallback_name``
    is used.
    """
    reading = OtodataReading()
    if (payload := manufacturer_data.get(OTODATA_MANUFACTURER_ID)) is not None:
        parse_payload(payload, reading)
    name = local_name_from_raw(raw) if raw is not None else fallback_name
    if name:
        parse_name(name, reading)
    return reading
