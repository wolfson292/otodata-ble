# Otodata BLE

Home Assistant integration for Otodata propane tank monitors (tested with a
cellular TM6030). It reads the monitor's Bluetooth broadcasts through any
Bluetooth adapter or ESPHome Bluetooth proxy in range, so no cloud account is
needed.

## Installation

1. In HACS / Marketplace, add `https://github.com/wolfson292/otodata-ble` as a
   custom repository (category: Integration) and download **Otodata BLE**.
2. Restart Home Assistant.
3. The monitor shows up under **Settings > Devices & services** as a discovered
   device. Click **Add**.

## Entities

| Entity | Source | Notes |
| --- | --- | --- |
| Tank level | Advertised name (`level: 68 % horiz`) | Whole percent, what the monitor displays |
| Tank level (precise) | `OTOTELE` data packet | Hundredths of a percent |
| Cell signal strength | Advertised name (`AT&T R1\|-75`) | dBm, diagnostic |
| Cellular carrier | Advertised name | Diagnostic |
| Bluetooth signal strength | Advertisement RSSI | Diagnostic |
| Advertised name, Info / Telemetry / Status packet | Raw data | Diagnostic, for decoding work |

The monitor rotates its local name between the level, the cell signal and its
model and serial. The name is only in the scan response, so the proxy must scan
actively. The integration asks for active scanning.

Home Assistant keeps the longest name it has seen for a device, so the shorter
level name would normally be hidden behind the cell signal name. When the
advertisement came through an ESPHome proxy, the integration reads the name
from the raw advertisement bytes instead, which always hold the current one.

## Protocol

Manufacturer data for company ID 0x03B1 (945) starts with a 7 character packet
type:

| Type | Decoded |
| --- | --- |
| `OTO3281` | Serial number, u32 little-endian at bytes 7-10 |
| `OTOTELE` | Tank level, u16 little-endian at bytes 9-10, hundredths of a percent |
| `OTOSTAT` | Not decoded yet |

### What a cellular TM6030 actually sends

An hour of packets from a cellular TM6030 (firmware bytes `0d 12 10 01 76`)
through an ESPHome proxy contained only:

- `OTO3281` with the serial, the same every time
- An iBeacon: UUID `a4552f9f-4317-4e99-8923-0d3c393c43c7`, major `ffff`,
  minor `01ff`, the same every time
- Scan responses (appearance `0x0200`) with the rotating names `level: 68 % horiz`,
  `AT&T         R1|-75`, `TM6030 20152626` and `unit sleeping`

No `OTOTELE` or `OTOSTAT` packets came through, and neither the level nor the
cell signal appears in any binary field. On this unit the names are the only
source for both. The precise level sensor is created only if an `OTOTELE`
packet ever arrives, and the integration logs the first one it sees at INFO.

### Why the integration polls

Home Assistant only passes an advertisement on to integrations when the merged
data for the device changes, and it keeps the longest name it has seen. This
monitor repeats one info packet, and its 19-character cell name outlasts the
17-character level name. So after setup, no level name ever reached the
integration. Every half second the integration reads each scanner's last raw
packet for the monitor (a dictionary lookup) and decodes any new one.

Telemetry decoding follows the notes in
[jterrace/ha-otodata-ble](https://github.com/jterrace/ha-otodata-ble/blob/main/docs/tech-info.md).

## Debug logging

```yaml
logger:
  logs:
    custom_components.otodata_ble: debug
```

Every advertisement is then logged with its payload and raw bytes.

## Development

```
uv venv --python 3.14 && uv pip install pytest-homeassistant-custom-component
pytest
```
