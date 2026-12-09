"""Tests for setup, sensors and the config flow, through Home Assistant's Bluetooth stack."""

import time

import pytest
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from homeassistant import config_entries
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_get_advertisement_callback,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.otodata_ble.const import DOMAIN

from .samples import INFO, NAME_CELL, NAME_LEVEL, NAME_MODEL, STATUS, TELEMETRY, raw_with

ADDRESS = "E8:14:F1:97:C2:71"
PREFIX = "sensor.otodata_tank_monitor"


def _service_info(
    payload: bytes | None, name: str | None, merged_name: str | None = None, rssi: int = -96
) -> BluetoothServiceInfoBleak:
    mfr = {945: payload} if payload is not None else {}
    shown = merged_name or name or ADDRESS
    advertisement = AdvertisementData(
        local_name=shown,
        manufacturer_data=mfr,
        service_data={},
        service_uuids=[],
        tx_power=None,
        rssi=rssi,
        platform_data=(),
    )
    return BluetoothServiceInfoBleak(
        name=shown,
        address=ADDRESS,
        rssi=rssi,
        manufacturer_data=mfr,
        service_data={},
        service_uuids=[],
        source="pool-antenna",
        device=BLEDevice(ADDRESS, shown, {}),
        advertisement=advertisement,
        connectable=False,
        time=time.monotonic(),
        tx_power=None,
        raw=raw_with(payload, name),
    )


def _inject(hass: HomeAssistant, info: BluetoothServiceInfoBleak) -> None:
    async_get_advertisement_callback(hass)(info)


@pytest.fixture
async def entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=ADDRESS, title="Otodata", version=2)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_sensors_from_rotating_advertisements(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    assert entry.state is ConfigEntryState.LOADED

    _inject(hass, _service_info(INFO, NAME_MODEL))
    await hass.async_block_till_done()
    _inject(hass, _service_info(TELEMETRY, NAME_CELL))
    await hass.async_block_till_done()
    # The merged name is stuck on the longer cell name; the raw bytes hold the level.
    _inject(hass, _service_info(STATUS, NAME_LEVEL, merged_name=NAME_CELL))
    await hass.async_block_till_done()

    device = dr.async_get(hass).async_get_device_by_connection(
        (dr.CONNECTION_BLUETOOTH, ADDRESS), entry.entry_id
    )
    assert device is not None
    assert device.model == "TM6030"
    assert device.serial_number == "20152626"
    assert device.manufacturer == "Otodata"

    states = {
        s.entity_id: s.state for s in hass.states.async_all("sensor")
    }
    assert float(states[f"{PREFIX}_tank_level"]) == 68
    assert float(states[f"{PREFIX}_tank_level_precise"]) == pytest.approx(32.64)
    assert float(states[f"{PREFIX}_cell_signal_strength"]) == -75
    assert states[f"{PREFIX}_cellular_carrier"] == "AT&T"
    assert float(states[f"{PREFIX}_bluetooth_signal_strength"]) == -96
    assert states[f"{PREFIX}_info_packet"] == INFO.hex()
    assert states[f"{PREFIX}_telemetry_packet"] == TELEMETRY.hex()
    assert states[f"{PREFIX}_status_packet"] == STATUS.hex()
    assert states[f"{PREFIX}_advertised_name"] == NAME_LEVEL
    assert states[f"{PREFIX}_binary_data"] == f"m945:{STATUS.hex()}"

    level = hass.states.get(f"{PREFIX}_tank_level")
    assert level.attributes["unit_of_measurement"] == "%"
    assert level.attributes["state_class"] == "measurement"

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_bluetooth_discovery_flow(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_BLUETOOTH},
        data=_service_info(INFO, NAME_MODEL),
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "bluetooth_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == ADDRESS


async def test_discovery_rejects_other_devices(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_BLUETOOTH},
        data=_service_info(b"NOTOTODATA12345", None),
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_supported"


async def test_user_flow_no_devices(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"


class _FakeScanner:
    def __init__(self) -> None:
        self.source = "pool-antenna"
        self._previous_service_info: dict[str, BluetoothServiceInfoBleak] = {}


class _FakeScannerDevice:
    def __init__(self, scanner: _FakeScanner) -> None:
        self.scanner = scanner


async def test_raw_poller_reads_packets_home_assistant_filters_out(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """The level name never changes the merged data, so only the poller sees it."""
    from datetime import timedelta
    from unittest.mock import patch

    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    scanner = _FakeScanner()
    with patch(
        "custom_components.otodata_ble.poller.async_scanner_devices_by_address",
        return_value=[_FakeScannerDevice(scanner)],
    ):
        # Merged name stuck on the longer cell name; this packet is the level name.
        scanner._previous_service_info[ADDRESS] = _service_info(
            INFO, NAME_LEVEL, merged_name=NAME_CELL
        )
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
        await hass.async_block_till_done()
        assert float(hass.states.get(f"{PREFIX}_tank_level").state) == 68

        scanner._previous_service_info[ADDRESS] = _service_info(
            INFO, "level: 67 % horiz", merged_name=NAME_CELL
        )
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
        await hass.async_block_till_done()
        assert float(hass.states.get(f"{PREFIX}_tank_level").state) == 67

        scanner._previous_service_info[ADDRESS] = _service_info(
            INFO, "AT&T         R1|-81", merged_name="AT&T         R1|-81"
        )
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3))
        await hass.async_block_till_done()
        assert float(hass.states.get(f"{PREFIX}_cell_signal_strength").state) == -81


async def test_binary_data_change_is_logged(
    hass: HomeAssistant, entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    """A new kind of data packet is recorded and logged as a warning."""
    _inject(hass, _service_info(INFO, None))
    await hass.async_block_till_done()
    assert "binary data changed" not in caplog.text

    _inject(hass, _service_info(TELEMETRY, None))
    await hass.async_block_till_done()
    assert "binary data changed" in caplog.text
    assert hass.states.get(f"{PREFIX}_binary_data").state == f"m945:{TELEMETRY.hex()}"


async def test_unrecognised_name_is_logged(
    hass: HomeAssistant, entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    _inject(hass, _service_info(INFO, "unit sleeping"))
    await hass.async_block_till_done()
    assert "unrecognised name" not in caplog.text
    _inject(hass, _service_info(INFO, "trbl:ACC (12.3)"))
    await hass.async_block_till_done()
    assert "unrecognised name 'trbl:ACC (12.3)'" in caplog.text
