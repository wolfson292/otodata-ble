"""Tests for the on-demand and daily reading fetch over a Bluetooth connection."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.otodata_ble import fetch as fetch_module

from .samples import INFO, NAME_LEVEL, TELEMETRY
from .test_init import ADDRESS, PREFIX, _inject, _service_info

BUTTON = "button.otodata_tank_monitor_fetch_reading"


class FakeChar:
    def __init__(self, uuid: str, handle: int, properties: list[str]) -> None:
        self.uuid = uuid
        self.handle = handle
        self.description = "fake"
        self.properties = properties
        self.descriptors: list[Any] = []


class FakeService:
    def __init__(self, uuid: str, handle: int, chars: list[FakeChar]) -> None:
        self.uuid = uuid
        self.handle = handle
        self.description = "fake"
        self.characteristics = chars


DIS = "0000180a-0000-1000-8000-00805f9b34fb"
MODEL = "00002a24-0000-1000-8000-00805f9b34fb"
FIRMWARE = "00002a26-0000-1000-8000-00805f9b34fb"
DFU_CTRL = "7f310104-ca6a-455d-9522-2c9a43481b5d"


class FakeClient:
    def __init__(self, *, uart: bool = True) -> None:
        services = [
            FakeService(
                DIS,
                10,
                [FakeChar(MODEL, 11, ["read"]), FakeChar(FIRMWARE, 13, ["read"])],
            ),
            FakeService(
                "7f311ea3-ca6a-455d-9522-2c9a43481b5d",
                40,
                [FakeChar(DFU_CTRL, 41, ["read", "write", "notify"])],
            ),
        ]
        if uart:
            services.append(
                FakeService(
                    fetch_module.OTODATA_UART_SERVICE,
                    20,
                    [
                        FakeChar(fetch_module.OTODATA_UART_RX, 21, ["write-without-response", "write"]),
                        FakeChar(fetch_module.OTODATA_UART_TX, 23, ["notify"]),
                    ],
                )
            )
        self.services = services
        self.values = {MODEL: b"TM6030", FIRMWARE: b"1.118\x00"}
        self.reads: list[str] = []
        self.writes: list[tuple[str, bytes, bool]] = []
        self.notify: dict[str, Any] = {}
        self.disconnected = False

    async def read_gatt_char(self, char: FakeChar) -> bytearray:
        self.reads.append(char.uuid)
        return bytearray(self.values[char.uuid])

    async def start_notify(self, char: FakeChar, callback: Any) -> None:
        self.notify[char.uuid] = callback

    async def stop_notify(self, char: FakeChar) -> None:
        self.notify.pop(char.uuid, None)

    async def write_gatt_char(self, char: FakeChar, data: bytes, response: bool) -> None:
        self.writes.append((char.uuid, data, response))
        if cb := self.notify.get(fetch_module.OTODATA_UART_TX):
            cb(char, bytearray(b"OK\r\n"))

    async def disconnect(self) -> None:
        self.disconnected = True


@pytest.fixture
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetch_module, "LISTEN_SECONDS", 0)
    monkeypatch.setattr(fetch_module, "TELEMETRY_WAIT", 5)


def _patches(client: FakeClient | Exception | None, connectable: bool = True):
    async def _connect(*_args: Any, **_kwargs: Any) -> FakeClient:
        if isinstance(client, Exception):
            raise client
        return client

    return (
        patch.object(
            fetch_module,
            "async_ble_device_from_address",
            return_value=BLEDevice(ADDRESS, "otodata", {}) if connectable else None,
        ),
        patch.object(fetch_module, "establish_connection", side_effect=_connect),
    )


async def _press(hass: HomeAssistant) -> None:
    # Sensors are only available once the monitor has been heard.
    _inject(hass, _service_info(INFO, NAME_LEVEL))
    await hass.async_block_till_done()
    await hass.services.async_call("button", "press", {"entity_id": BUTTON}, blocking=True)
    await hass.async_block_till_done()


def _log_entries(hass: HomeAssistant) -> list[dict[str, Any]]:
    path = Path(hass.config.path("otodata_ble", ADDRESS.replace(":", "").lower() + ".jsonl"))
    return [json.loads(line) for line in path.read_text().splitlines()]


async def test_button_fetch_success(
    hass: HomeAssistant, entry: MockConfigEntry, fast: None
) -> None:
    _inject(hass, _service_info(INFO, NAME_LEVEL))
    await hass.async_block_till_done()
    client = FakeClient()
    p1, p2 = _patches(client)
    with p1, p2:
        await _press(hass)
        assert client.writes == [(fetch_module.OTODATA_UART_RX, b"@read\r\n", True)]
        assert client.disconnected
        # DFU service is never touched
        assert DFU_CTRL not in client.reads
        assert DFU_CTRL not in client.notify
        assert "waiting" in hass.states.get(f"{PREFIX}_fetch_status").state

        # The monitor answers with a telemetry advertisement
        _inject(hass, _service_info(TELEMETRY, NAME_LEVEL))
        await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(f"{PREFIX}_fetch_status").state == "ok"
    assert float(hass.states.get(f"{PREFIX}_tank_level_precise").state) == pytest.approx(32.64)
    assert float(hass.states.get(f"{PREFIX}_battery_voltage").state) == pytest.approx(7.232)
    assert hass.states.get(f"{PREFIX}_model_gatt").state == "TM6030"
    assert hass.states.get(f"{PREFIX}_firmware_revision_gatt").state == "1.118"
    assert hass.states.get(f"{PREFIX}_command_channel").state == "Otodata UART"
    assert hass.states.get(f"{PREFIX}_last_fetch_attempt").state not in ("unknown", "unavailable")
    assert hass.states.get(f"{PREFIX}_last_fetched_reading").state not in ("unknown", "unavailable")

    await hass.async_block_till_done(wait_background_tasks=True)
    kinds = [e["kind"] for e in _log_entries(hass)]
    for kind in ("advertisement", "fetch_start", "gatt_read", "gatt_profile", "gatt_notify", "gatt_write", "fetch_end"):
        assert kind in kinds
    end = [e for e in _log_entries(hass) if e["kind"] == "fetch_end"][-1]
    assert end["result"] == "ok"
    assert end["level"] == pytest.approx(32.64)


async def test_fetch_without_connectable_proxy(
    hass: HomeAssistant, entry: MockConfigEntry, fast: None
) -> None:
    p1, p2 = _patches(None, connectable=False)
    with p1, p2:
        await _press(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert "no Bluetooth adapter or proxy" in hass.states.get(f"{PREFIX}_fetch_status").state


async def test_fetch_connection_error(
    hass: HomeAssistant, entry: MockConfigEntry, fast: None
) -> None:
    p1, p2 = _patches(BleakError("out of connection slots"))
    with p1, p2:
        await _press(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get(f"{PREFIX}_fetch_status").state
    assert state == "failed: connection error: out of connection slots"


async def test_fetch_no_command_channel(
    hass: HomeAssistant, entry: MockConfigEntry, fast: None
) -> None:
    client = FakeClient(uart=False)
    p1, p2 = _patches(client)
    with p1, p2:
        await _press(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert client.writes == []
    assert "no command characteristic" in hass.states.get(f"{PREFIX}_fetch_status").state


async def test_fetch_times_out_without_telemetry(
    hass: HomeAssistant, entry: MockConfigEntry, fast: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fetch_module, "TELEMETRY_WAIT", 0.05)
    p1, p2 = _patches(FakeClient())
    with p1, p2:
        await _press(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert "no telemetry advertisement" in hass.states.get(f"{PREFIX}_fetch_status").state


async def test_daily_schedule(
    hass: HomeAssistant, entry: MockConfigEntry, fast: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fetch_module, "TELEMETRY_WAIT", 0.05)
    client = FakeClient()
    p1, p2 = _patches(client)
    fetcher = entry.runtime_data.fetcher
    _inject(hass, _service_info(INFO, NAME_LEVEL))
    await hass.async_block_till_done()
    now = dt_util.utcnow()

    async def _fire(delta: timedelta) -> None:
        async_fire_time_changed(hass, now + delta)
        await hass.async_block_till_done(wait_background_tasks=True)

    with p1, p2:
        # First check runs 10 minutes after setup; nothing has been fetched yet.
        await _fire(timedelta(minutes=11))
        assert len(client.writes) == 1
        assert fetcher.last_attempt is not None
        # Hourly check: not due until 24 hours after the last attempt.
        fetcher.last_attempt = dt_util.utcnow() - timedelta(hours=23)
        await _fire(timedelta(hours=1, minutes=12))
        assert len(client.writes) == 1
        fetcher.last_attempt = dt_util.utcnow() - timedelta(hours=24, minutes=1)
        await _fire(timedelta(hours=2, minutes=13))
        assert len(client.writes) == 2


async def test_last_attempt_survives_restart(
    hass: HomeAssistant, fast: None, hass_storage: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fetch_module, "TELEMETRY_WAIT", 0.05)
    entry = MockConfigEntry(domain="otodata_ble", unique_id=ADDRESS, title="Otodata", version=2)
    entry.add_to_hass(hass)
    stamp = (dt_util.utcnow() - timedelta(hours=3)).isoformat()
    hass_storage[f"otodata_ble.{entry.entry_id}"] = {
        "version": 1,
        "minor_version": 1,
        "key": f"otodata_ble.{entry.entry_id}",
        "data": {"last_attempt": stamp},
    }
    client = FakeClient()
    p1, p2 = _patches(client)
    with p1, p2:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.runtime_data.fetcher.last_attempt == dt_util.parse_datetime(stamp)
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=11))
        await hass.async_block_till_done(wait_background_tasks=True)
        # Fetched 3 hours ago, so the first check does not fetch again.
        assert client.writes == []


async def test_diagnostics(hass: HomeAssistant, entry: MockConfigEntry, fast: None) -> None:
    from custom_components.otodata_ble.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    _inject(hass, _service_info(TELEMETRY, NAME_LEVEL))
    await hass.async_block_till_done()
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["decoded_fields"]["OTOTELE"]["value_raw"] == 3264
    assert diag["sensor_values"]["tank_level_precise"] == pytest.approx(32.64)
    assert diag["recent_packets"][0]["kind"] == "advertisement"
