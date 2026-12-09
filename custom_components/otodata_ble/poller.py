"""Reads each proxy's latest raw advertisement for the monitor.

Home Assistant only passes an advertisement on to integrations when the merged
data for the device changes. It also keeps the longest name it has seen. An
Otodata monitor repeats the same manufacturer data and rotates its name between
values of different lengths, so most of its names, including the level, never
reach an integration.

Each scanner keeps the last advertisement it received from every device,
including the raw bytes of that exact packet. Polling that lets the integration
see the rotating names. It's a dictionary lookup per scanner, cheap enough to
run every half second.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
import logging

from homeassistant.components.bluetooth import (
    BluetoothChange,
    async_scanner_devices_by_address,
)
from homeassistant.components.bluetooth.passive_update_processor import (
    PassiveBluetoothProcessorCoordinator,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval

_LOGGER = logging.getLogger(__name__)

POLL_INTERVAL = timedelta(seconds=0.5)


@callback
def async_start_raw_poller(
    hass: HomeAssistant,
    coordinator: PassiveBluetoothProcessorCoordinator,
    address: str,
) -> CALLBACK_TYPE:
    """Feed new raw packets from every scanner to the coordinator."""
    last_raw: dict[str, bytes] = {}
    warned = False

    @callback
    def _poll(_now: object = None) -> None:
        nonlocal warned
        for scanner_device in async_scanner_devices_by_address(
            hass, address, connectable=False
        ):
            scanner = scanner_device.scanner
            history = getattr(scanner, "_previous_service_info", None)
            if not isinstance(history, dict):
                if not warned:
                    warned = True
                    _LOGGER.warning(
                        "Scanner %s does not expose its advertisement history; "
                        "only advertisements Home Assistant passes on will be read",
                        scanner.source,
                    )
                continue
            info = history.get(address)
            raw = getattr(info, "raw", None) if info is not None else None
            if not raw or last_raw.get(scanner.source) == raw:
                continue
            last_raw[scanner.source] = raw
            coordinator._async_handle_bluetooth_event(  # noqa: SLF001
                info, BluetoothChange.ADVERTISEMENT
            )

    cancel: Callable[[], None] = async_track_time_interval(
        hass, _poll, POLL_INTERVAL, name="otodata_ble raw poller"
    )
    return cancel
