"""Diagnostics: everything decoded so far plus the latest connection session."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import OtodataConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: OtodataConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    data = entry.runtime_data
    return {
        "address": data.device.address,
        "model": data.device.model,
        "serial": data.device.serial,
        "decoded_fields": data.device.latest_fields,
        "sensor_values": {
            key.key: value for key, value in data.processor.data.entity_data.items()
        },
        "last_fetch_attempt": data.fetcher.last_attempt,
        "last_connection_session": data.fetcher.last_session,
        "packet_log_file": str(data.packet_log.path),
        "recent_packets": list(data.packet_log.recent),
    }
