"""Tests for the advertisement decoder."""

import pytest

from custom_components.otodata_ble.parser import (
    OTODATA_MANUFACTURER_ID,
    OtodataReading,
    local_name_from_raw,
    parse_advertisement,
    parse_name,
    parse_payload,
)

from .samples import INFO, NAME_CELL, NAME_LEVEL, NAME_MODEL, STATUS, TELEMETRY, raw_with


def test_info_packet() -> None:
    reading = OtodataReading()
    parse_payload(INFO, reading)
    assert reading.packet_type == "OTO3281"
    assert reading.serial == 20152626
    assert reading.payload_hex == INFO.hex()


def test_telemetry_packet() -> None:
    reading = OtodataReading()
    parse_payload(TELEMETRY, reading)
    assert reading.packet_type == "OTOTELE"
    assert reading.level_precise == pytest.approx(32.64)


def test_telemetry_out_of_range_is_dropped() -> None:
    reading = OtodataReading()
    parse_payload(b"OTOTELE\x02\x00\xff\xff" + bytes(13), reading)
    assert reading.packet_type == "OTOTELE"
    assert reading.level_precise is None


def test_status_packet_is_kept_raw() -> None:
    reading = OtodataReading()
    parse_payload(STATUS, reading)
    assert reading.packet_type == "OTOSTAT"
    assert reading.payload_hex == STATUS.hex()


@pytest.mark.parametrize("payload", [b"", b"OTO", b"ABCDEFGHIJK", b"\xff" * 20])
def test_not_otodata(payload: bytes) -> None:
    reading = OtodataReading()
    parse_payload(payload, reading)
    assert reading.packet_type is None


def test_level_name() -> None:
    reading = OtodataReading()
    parse_name(NAME_LEVEL, reading)
    assert reading.level_name == 68
    assert reading.orientation == "horiz"


def test_level_name_with_decimal() -> None:
    reading = OtodataReading()
    parse_name("level: 32.6 % vertical", reading)
    assert reading.level_name == pytest.approx(32.6)
    assert reading.orientation == "vertical"


def test_cell_name() -> None:
    reading = OtodataReading()
    parse_name(NAME_CELL, reading)
    assert reading.carrier == "AT&T"
    assert reading.cell_registration == "R1"
    assert reading.cell_signal == -75
    assert reading.level_name is None


def test_cell_name_three_digits() -> None:
    reading = OtodataReading()
    parse_name("AT&T         R1|-105", reading)
    assert reading.cell_signal == -105


def test_model_name() -> None:
    reading = OtodataReading()
    parse_name(NAME_MODEL, reading)
    assert reading.model == "TM6030"
    assert reading.name_serial == 20152626


@pytest.mark.parametrize("name", ["unit sleeping", "trbl:ACC (12.3)"])
def test_status_names(name: str) -> None:
    reading = OtodataReading()
    parse_name(name, reading)
    assert reading.status_text == name
    assert reading.level_name is None


def test_name_from_raw() -> None:
    assert local_name_from_raw(raw_with(INFO, NAME_LEVEL)) == NAME_LEVEL
    assert local_name_from_raw(raw_with(INFO, None)) is None
    assert local_name_from_raw(None) is None
    # Truncated structure stops cleanly
    assert local_name_from_raw(b"\x05\x09ab") is None


def test_raw_name_beats_stale_merged_name() -> None:
    """Home Assistant keeps the longest name; the raw bytes have the current one."""
    reading = parse_advertisement(
        {OTODATA_MANUFACTURER_ID: TELEMETRY}, raw_with(TELEMETRY, NAME_LEVEL), NAME_CELL
    )
    assert reading.level_name == 68
    assert reading.cell_signal is None
    assert reading.level_precise == pytest.approx(32.64)


def test_raw_without_name_does_not_use_stale_name() -> None:
    reading = parse_advertisement(
        {OTODATA_MANUFACTURER_ID: INFO}, raw_with(INFO, None), NAME_CELL
    )
    assert reading.name is None
    assert reading.cell_signal is None
    assert reading.serial == 20152626


def test_no_raw_falls_back_to_merged_name() -> None:
    reading = parse_advertisement({OTODATA_MANUFACTURER_ID: INFO}, None, NAME_CELL)
    assert reading.cell_signal == -75
