"""The Otodata BLE integration."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from homeassistant.components.bluetooth import BluetoothScanningMode
from homeassistant.components.bluetooth.passive_update_processor import (
    PassiveBluetoothDataProcessor,
    PassiveBluetoothProcessorCoordinator,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback

from .device import OtodataDevice
from .fetch import OtodataFetcher
from .packetlog import PacketLog
from .poller import async_start_raw_poller

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BUTTON]

_LOGGER = logging.getLogger(__name__)


@dataclass
class OtodataData:
    """Runtime data for one monitor."""

    coordinator: PassiveBluetoothProcessorCoordinator
    processor: PassiveBluetoothDataProcessor[Any, Any]
    device: OtodataDevice
    fetcher: OtodataFetcher
    packet_log: PacketLog


type OtodataConfigEntry = ConfigEntry[OtodataData]


async def async_setup_entry(hass: HomeAssistant, entry: OtodataConfigEntry) -> bool:
    """Set up an Otodata monitor from a config entry."""
    address = entry.unique_id
    assert address is not None
    packet_log = PacketLog(hass, address)
    device = OtodataDevice(address, packet_log)
    # ACTIVE so ESPHome proxies request the scan response, which carries the
    # rotating name with the level and cell signal.
    coordinator = PassiveBluetoothProcessorCoordinator(
        hass,
        _LOGGER,
        address=address,
        mode=BluetoothScanningMode.ACTIVE,
        update_method=device.update,
    )
    processor: PassiveBluetoothDataProcessor[Any, Any] = PassiveBluetoothDataProcessor(
        lambda update: update
    )

    @callback
    def _push(values: dict[str, Any]) -> None:
        """Send values found over a connection to the sensors."""
        processor.async_handle_update(device.build_update(values))

    fetcher = OtodataFetcher(hass, entry, device, packet_log, _push)
    entry.runtime_data = OtodataData(coordinator, processor, device, fetcher, packet_log)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Start only after the platforms have subscribed.
    entry.async_on_unload(coordinator.async_start())
    entry.async_on_unload(async_start_raw_poller(hass, coordinator, address))
    await fetcher.async_load()
    entry.async_on_unload(fetcher.async_start_schedule())
    return True


async def async_unload_entry(hass: HomeAssistant, entry: OtodataConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
