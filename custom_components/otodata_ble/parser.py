"""Decoder for Otodata tank monitor Bluetooth advertisements.

Pure Python with no Home Assistant imports, so it can be unit tested on its own.

An Otodata monitor (e.g. the cellular TM6030) sends two kinds of data:

* Manufacturer specific data for company ID 0x03B1 (945). The payload starts with
  a 7 character ASCII packet type: ``OTO3281`` (device info), ``OTOTELE``
  (telemetry, tank level in hundredths of a percent) or ``OTOSTAT`` (status).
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
PACKET_TYPE_LENGTH = 7

_AD_TYPE_SHORT_NAME = 0x08
_AD_TYPE_COMPLETE_NAME = 0x09

_INFO_MIN_LENGTH = 11
_TELEMETRY_MIN_LENGTH = 11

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
    extra: dict[str, object] = field(default_factory=dict)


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


def parse_payload(payload: bytes, reading: OtodataReading) -> None:
    """Decode a manufacturer data payload (company ID already removed)."""
    ptype = packet_type(payload)
    if ptype is None:
        return
    reading.packet_type = ptype
    reading.payload_hex = payload.hex()
    if ptype == PACKET_INFO and len(payload) >= _INFO_MIN_LENGTH:
        reading.serial = int.from_bytes(payload[7:11], "little")
    elif ptype == PACKET_TELEMETRY and len(payload) >= _TELEMETRY_MIN_LENGTH:
        level = int.from_bytes(payload[9:11], "little") / 100
        if 0.0 <= level <= 100.0:
            reading.level_precise = level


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
