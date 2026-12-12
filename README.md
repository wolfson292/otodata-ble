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
| Tank level (precise) | `OTOTELE` packet | Hundredths of a percent |
| Cell signal strength | Advertised name (`AT&T R1\|-75`) | dBm |
| Cellular carrier | Advertised name | |
| Battery voltage, Monitor temperature, Sensor trouble, Sensor type, Sensor ID, Tank table, Report index, Reading type, Raw reading, Extra reading type, Raw extra reading, Raw capacitance | `OTOTELE` packet | Created when the first telemetry packet arrives |
| Cell signal strength (status packet), Cellular network code, Cellular technology code, Cellular error, Cellular registration, Cellular last attempt / success | `OTOSTAT` packet | Created when the first status packet arrives |
| Firmware, Hardware, Bootloader, Device family, Model ID, Supported features, Processor type, Bluetooth transmit power | `OTO3281` packet | What the monitor's packet carries; most TM6030s send only the first four |
| Fetch reading (button), Fetch status, Last fetch attempt, Last fetched reading, Command channel | Bluetooth connection | See below |
| Manufacturer / Model / Serial number / Hardware / Firmware / Software revision / Device name (GATT) | Device Information service, read while connected | Only if the monitor has them |
| Bluetooth signal strength, Advertised name, Binary data, Info / Telemetry / Status / Other packet | Raw data | For decoding work |

All but the tank level are diagnostic entities.

## Fetching a reading

The monitor normally broadcasts its level only as a whole percent in its name.
Otodata's installer app gets the precise level by connecting and writing
`@read\r\n` to the monitor's command characteristic. The monitor then takes a
measurement and broadcasts it in an `OTOTELE` packet, which this integration
decodes like any other advertisement.

The integration does the same once every 24 hours (checked hourly, first check 10
minutes after start; the time of the last attempt survives restarts) and when
you press **Fetch reading**. Each fetch:

1. Connects through any adapter or proxy that allows connections and can hear
   the monitor. An ESPHome proxy needs `bluetooth_proxy: active: true`.
2. Reads every readable characteristic and subscribes to every notification,
   except the firmware update (DFU) services, which are never touched.
3. Writes `@read\r\n` to the Otodata UART RX characteristic
   (`38480102-b573-4296-b290-81a6e636605a`), or the Nordic UART one, listens 10
   seconds, and disconnects. No other command is ever sent.
4. Waits up to 5 minutes for the telemetry advertisement.

**Fetch status** shows the outcome: `ok`, or why it failed (no proxy that allows
connections, a connection error, no command characteristic, or no telemetry).
Each `@read` probably wakes the monitor's sensor, so the daily schedule is kept
deliberately infrequent to save its battery.

## Packet log

Every distinct advertisement, the full GATT profile, every characteristic value,
every notification and every command are appended as JSON lines to
`<config>/otodata_ble/<address>.jsonl` (rotated at 5 MB). New raw packets are also
logged at INFO, and the first telemetry or status packet in each run at WARNING.
The integration's diagnostics download includes the decoded fields, the last
connection session and the 200 most recent log entries.

The monitor rotates its local name between the level, the cell signal and its
model and serial. The name is only in the scan response, so the proxy must scan
actively. The integration asks for active scanning.

Home Assistant keeps the longest name it has seen for a device, so the shorter
level name would normally be hidden behind the cell signal name. When the
advertisement came through an ESPHome proxy, the integration reads the name
from the raw advertisement bytes instead, which always hold the current one.

## Protocol

From Otodata's Nee-Vo Tech app (`ca.otodata.library.ble`). Manufacturer data for
company ID 0x03B1 (945) starts with a 7 character packet type; offsets below
count from the byte after it.

| Type | Layout |
| --- | --- |
| `OTO3281` | 0-3 serial (u32 LE), 4 family, 5 hardware code, 6 hardware revision, 7 app version, 8 app build; long form adds 9 tx power (s8), 10-11 bootloader version and build, 12-13 model ID (u16 LE), 14 supported flags (1 satellite, 2 record, 4 BLE only, 8 A2C), 15 processor type |
| `OTOTELE` type 2 | 0 = 2, 1 value type (0 percentage, 1 distance, 8 pressure, ...), 2-4 value (u24 LE, `ffffff` invalid; percentage in hundredths), 5 trouble status, 6 battery (x 0.064 V), 7 temperature (x 0.5 - 40 C), 8 acquisition mode, 9 sensor ID, 10 tank table (0 horizontal, 1 vertical), 11 report index, 12 extra value type, 13-15 extra value |
| `OTOTELE` type 1 | 0 = 1, 1 battery, 2 temperature, 3 trouble status, 5-8 distance (u32 LE) |
| `OTOSTAT` type 1 | 0 = 1, 1-2 last attempt and 3-4 last success (u16 LE, units of 10 s), 5-8 network code (MCC and MNC, e.g. 310410), 9 technology, 10 signal (dBm, s8), 11 error, 12 registration (1 home, 5 roaming, 2 searching, 3 denied) |

The app never reads the rotating names; they are a human-readable copy.

### What a cellular TM6030 actually sends

An hour of packets from a cellular TM6030 (firmware bytes `0d 12 10 01 76`)
through an ESPHome proxy contained only:

- `OTO3281` with the serial, the same every time
- An iBeacon: UUID `a4552f9f-4317-4e99-8923-0d3c393c43c7`, major `ffff`,
  minor `01ff`, the same every time
- Scan responses (appearance `0x0200`) with the rotating names `level: 68 % horiz`,
  `AT&T         R1|-75`, `TM6030 20152626` and `unit sleeping`

No `OTOTELE` or `OTOSTAT` packets came through on their own, and neither the
level nor the cell signal appears in any binary field. The precise level needs a
fetch (above).

### Why the integration polls

Home Assistant only passes an advertisement on to integrations when the merged
data for the device changes, and it keeps the longest name it has seen. This
monitor repeats one info packet, and its 19-character cell name outlasts the
17-character level name. So after setup, no level name ever reached the
integration. Every half second the integration reads each scanner's last raw
packet for the monitor (a dictionary lookup) and decodes any new one.

The sample telemetry and status packets in the tests come from the notes in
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
