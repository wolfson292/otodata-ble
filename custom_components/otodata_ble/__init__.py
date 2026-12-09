"""The Otodata BLE integration."""

from __future__ import annotations

import logging

from homeassistant.components.bluetooth import BluetoothScanningMode
from homeassistant.components.bluetooth.passive_update_processor import (
    PassiveBluetoothProcessorCoordinator,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .device import OtodataDevice
from .poller import async_start_raw_poller

PLATFORMS: list[Platform] = [Platform.SENSOR]

_LOGGER = logging.getLogger(__name__)

type OtodataConfigEntry = ConfigEntry[PassiveBluetoothProcessorCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: OtodataConfigEntry) -> bool:
    """Set up an Otodata monitor from a config entry."""
    address = entry.unique_id
    assert address is not None
    device = OtodataDevice(address)
    # ACTIVE so ESPHome proxies request the scan response, which carries the
    # rotating name with the level and cell signal.
    coordinator = PassiveBluetoothProcessorCoordinator(
        hass,
        _LOGGER,
        address=address,
        mode=BluetoothScanningMode.ACTIVE,
        update_method=device.update,
    )
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Start only after the platforms have subscribed.
    entry.async_on_unload(coordinator.async_start())
    entry.async_on_unload(async_start_raw_poller(hass, coordinator, address))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: OtodataConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
