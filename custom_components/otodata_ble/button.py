"""A button that asks the monitor for a fresh reading."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OtodataConfigEntry

FETCH_BUTTON = ButtonEntityDescription(key="fetch_reading", translation_key="fetch_reading")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OtodataConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the fetch button."""
    async_add_entities([OtodataFetchButton(entry)])


class OtodataFetchButton(ButtonEntity):
    """Connects to the monitor and asks it for a reading."""

    _attr_has_entity_name = True
    entity_description = FETCH_BUTTON

    def __init__(self, entry: OtodataConfigEntry) -> None:
        """Initialize."""
        self._fetcher = entry.runtime_data.fetcher
        device = entry.runtime_data.device
        address = device.address
        self._attr_unique_id = f"{address}-fetch_reading"
        # Same name as the sensors' device, so the entity ID is stable.
        self._attr_device_info = device.device_info() | DeviceInfo(
            connections={(CONNECTION_BLUETOOTH, address)}
        )

    async def async_press(self) -> None:
        """Start a fetch; progress shows in the Fetch status sensor."""
        self._fetcher.async_request("button")
