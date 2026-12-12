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

from .samples import (
    INFO,
    NAME_CELL,
    NAME_LEVEL,
    NAME_MODEL,
    STATUS,
    TELEMETRY,
    raw_with,
)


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


def test_status_packet_keeps_payload() -> None:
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


# Raw packets captured from a cellular TM6030 through an ESPHome proxy, 2026-12-08.
CAPTURED = {
    "02010613ffb1034f544f33323831328133010d12100176": (None, 20152626),
    "031900020201060e09756e697420736c656570696e67": ("unit sleeping", None),
    "031900020201061009544d36303330203230313532363236": ("TM6030 20152626", None),
    "0319000202010612096c6576656c3a203638202520686f72697a": ("level: 68 % horiz", None),
    "0319000202010614094154265420202020202020202052317c2d3735": ("AT&T         R1|-75", None),
    "02010613ffb1034f544f33323831328133010d1210017612096c6576656c3a203638202520686f72697a": (
        "level: 68 % horiz",
        20152626,
    ),
    "0201061aff4c000215a4552f9f43174e9989230d3c393c43c7ffff01ffb0": (None, None),
}


@pytest.mark.parametrize(("raw_hex", "expected"), CAPTURED.items())
def test_captured_packets(raw_hex: str, expected: tuple[str | None, int | None]) -> None:
    from custom_components.otodata_ble.parser import parse_advertisement_data_raw

    name, serial = expected
    raw = bytes.fromhex(raw_hex)
    assert local_name_from_raw(raw) == name
    reading = parse_advertisement(parse_advertisement_data_raw(raw), raw, None)
    assert reading.serial == serial


def test_info_fields_short_form() -> None:
    """The TM6030 sends the short 9-byte info packet."""
    reading = OtodataReading()
    parse_payload(INFO, reading)
    f = reading.fields
    assert f["family"] == 13
    assert f["hardware_code"] == 0x12
    assert f["hardware_revision"] == 0x10
    assert f["app_version"] == 1
    assert f["app_build"] == 118
    assert "model_id" not in f


def test_info_fields_long_form() -> None:
    data = (20152626).to_bytes(4, "little") + bytes([13, 0x12, 0x10, 2, 5, 0xFC, 1, 3]) + (
        6030
    ).to_bytes(2, "little") + bytes([0b0101, 4])
    reading = OtodataReading()
    parse_payload(b"OTO3281" + data, reading)
    f = reading.fields
    assert f["tx_power"] == -4
    assert f["bootloader_version"] == 1
    assert f["bootloader_build"] == 3
    assert f["model_id"] == 6030
    assert f["supported"] == "satellite, BLE only"
    assert f["processor_type"] == 4


def test_telemetry_fields() -> None:
    reading = OtodataReading()
    parse_payload(TELEMETRY, reading)
    f = reading.fields
    assert f["telemetry_type"] == 2
    assert f["value_type"] == "percentage"
    assert f["value_raw"] == 3264
    assert f["trouble_status"] == "none"
    assert f["battery_voltage"] == pytest.approx(7.232)
    assert f["device_temperature"] == pytest.approx(2.0)
    assert f["acquisition_mode"] == "digital hall"
    assert f["sensor_id"] == 24
    assert f["tank_table"] == "horizontal"
    assert f["report_index"] == 0
    assert f["extra_value_type"] == "unknown"


def test_telemetry_three_byte_value_and_invalid() -> None:
    reading = OtodataReading()
    parse_payload(b"OTOTELE\x02\x00\xe3\x1a\x00" + bytes(11), reading)
    assert reading.level_precise == pytest.approx(68.83)
    reading = OtodataReading()
    parse_payload(b"OTOTELE\x02\x00\xff\xff\xff" + bytes(11), reading)
    assert reading.level_precise is None
    assert reading.fields["value_raw"] == 0xFFFFFF


def test_telemetry_non_percentage_is_not_a_level() -> None:
    reading = OtodataReading()
    parse_payload(b"OTOTELE\x02\x08\x10\x27\x00" + bytes(11), reading)
    assert reading.level_precise is None
    assert reading.fields["value_type"] == "pressure"
    assert reading.fields["value_raw"] == 10000


def test_telemetry_distance_type() -> None:
    reading = OtodataReading()
    parse_payload(b"OTOTELE\x01\x71\x54\x00\x00" + (1234).to_bytes(4, "little"), reading)
    f = reading.fields
    assert f["value_type"] == "distance"
    assert f["value_raw"] == 1234
    assert f["battery_voltage"] == pytest.approx(7.232)
    assert reading.level_precise is None


def test_status_fields() -> None:
    reading = OtodataReading()
    parse_payload(STATUS, reading)
    f = reading.fields
    assert f["network_code"] == 310410
    assert (f["network_mcc"], f["network_mnc"]) == ("310", "410")  # AT&T
    assert f["network_signal"] == -73
    assert f["network_technology"] == 7
    assert f["network_last_attempt"] == 1150
    assert f["network_last_success"] == 1150
    assert f["network_error"] == "none"
    assert f["registration_status"] == "abort"


def test_status_other_type_is_not_decoded() -> None:
    reading = OtodataReading()
    parse_payload(b"OTOSTAT\x02" + bytes(15), reading)
    assert reading.fields == {"status_type": 2}
