"""Advertisement samples.

INFO and the names were captured from a cellular TM6030 (serial 20152626) through
an ESPHome Bluetooth proxy. TELEMETRY and STATUS are from the protocol notes in
https://github.com/jterrace/ha-otodata-ble (docs/tech-info.md).
"""

INFO = bytes.fromhex("4f544f33323831328133010d12100176")
TELEMETRY = bytes.fromhex("4f544f54454c450200c00c0000715406180000ff00000000")  # 32.64 %
STATUS = bytes.fromhex("4f544f5354415401730073008abc040007b7000000000000")

NAME_LEVEL = "level: 68 % horiz"
NAME_CELL = "AT&T         R1|-75"
NAME_MODEL = "TM6030 20152626"


def ad(ad_type: int, data: bytes) -> bytes:
    """Build one [length][type][data] advertisement structure."""
    return bytes([len(data) + 1, ad_type]) + data


def raw_with(payload: bytes | None, name: str | None) -> bytes:
    """Raw advertisement plus scan response, as an ESPHome proxy forwards them."""
    raw = ad(0x01, b"\x06")
    if payload is not None:
        raw += ad(0xFF, b"\xb1\x03" + payload)
    if name is not None:
        raw += ad(0x09, name.encode())
    return raw
