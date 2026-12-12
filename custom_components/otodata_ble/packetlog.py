"""A durable log of every distinct packet and Bluetooth session.

The monitor may carry data nobody has decoded yet. Each distinct advertisement,
every characteristic read and notification, and every command written is
appended as one JSON line to ``<config>/otodata_ble/<address>.jsonl`` so it can
be studied later. The file rotates at 5 MB, keeping one previous file.
"""

from __future__ import annotations

import json
import logging
from collections import OrderedDict, deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant, callback

_LOGGER = logging.getLogger(__name__)

MAX_BYTES = 5 * 1024 * 1024
SEEN_LIMIT = 2000
RECENT_LIMIT = 200


class PacketLog:
    """Append-only JSON lines file, written from the executor."""

    def __init__(self, hass: HomeAssistant, address: str) -> None:
        """Initialize."""
        self._hass = hass
        self.path = Path(hass.config.path("otodata_ble", f"{address.replace(':', '').lower()}.jsonl"))
        self._seen: OrderedDict[bytes, None] = OrderedDict()
        self.recent: deque[dict[str, Any]] = deque(maxlen=RECENT_LIMIT)
        self._failed = False

    def is_new(self, raw: bytes) -> bool:
        """Return True the first time a raw packet is seen (recently)."""
        if raw in self._seen:
            self._seen.move_to_end(raw)
            return False
        self._seen[raw] = None
        if len(self._seen) > SEEN_LIMIT:
            self._seen.popitem(last=False)
        return True

    @callback
    def async_write(self, kind: str, **data: Any) -> None:
        """Record one entry."""
        entry = {"time": datetime.now(UTC).isoformat(timespec="milliseconds"), "kind": kind}
        entry.update(data)
        self.recent.append(entry)
        line = json.dumps(entry, default=str, separators=(",", ":"))
        self._hass.async_add_executor_job(self._append, line)

    def _append(self, line: str) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists() and self.path.stat().st_size > MAX_BYTES:
                self.path.replace(self.path.with_suffix(".jsonl.1"))
            with self.path.open("a", encoding="utf-8") as file:
                file.write(line + "\n")
        except OSError as err:
            if not self._failed:
                self._failed = True
                _LOGGER.warning("Cannot write the packet log %s: %s", self.path, err)
