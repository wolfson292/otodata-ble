"""Fixtures for Otodata BLE tests."""

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.otodata_ble.const import DOMAIN

ADDRESS = "E8:14:F1:97:C2:71"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration from custom_components."""


@pytest.fixture(autouse=True)
def auto_mock_bluetooth(mock_bluetooth: None) -> None:
    """Keep Bluetooth away from real adapters."""


@pytest.fixture(autouse=True)
def packet_log_in_tmp(hass, tmp_path, monkeypatch) -> None:
    """Write the packet log under a temporary config directory."""
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))


@pytest.fixture
async def entry(hass: HomeAssistant) -> MockConfigEntry:
    """A loaded config entry for the monitor."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=ADDRESS, title="Otodata", version=2)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
