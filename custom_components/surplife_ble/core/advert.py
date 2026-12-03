"""Device details from a Surplife lamp's BLE advertisement.

The lamps advertise service data under a ``00005aXX-...`` UUID. Layout, from
two captures (a product 170 lamp and a 0xC2 curtain) and the app's
``ZGHBDevice.setDeviceInfo``, which reads the product ID at offsets 10-11
because it counts the two UUID bytes in front:

    byte  0      unknown (0x56, 0x80)
    byte  1      0x07
    bytes 2-7    the lamp's MAC address
    bytes 8-9    product ID, big endian (00 AA = 170, 00 C2 = curtain)
    byte  10     firmware version
    byte  11     LED version (the same as EA 81 state byte 5)
    bytes 12-13  unknown

This gives the product before Home Assistant ever connects to the lamp.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

SERVICE_DATA_PREFIX = "00005a"
_MIN_LENGTH = 12


@dataclass(frozen=True)
class AdvertInfo:
    """What a lamp says about itself in its advertisement."""

    product_id: int
    firmware_version: int
    led_version: int

    @property
    def version_label(self) -> str:
        """The app's version string without its unknown last field, e.g. ``BT.5F.00AA.0B``."""
        return f"BT.{self.firmware_version:02X}.{self.product_id:04X}.{self.led_version:02X}"


def _mac_bytes(address: str) -> bytes | None:
    parts = address.replace("-", ":").split(":")
    if len(parts) != 6:
        return None
    try:
        return bytes(int(part, 16) for part in parts)
    except ValueError:
        return None


def parse_service_data(
    service_data: Mapping[str, bytes], address: str | None = None
) -> AdvertInfo | None:
    """Read the product from a lamp's service data, or None if it isn't there.

    When ``address`` is given, the MAC inside the payload must match it, so
    another vendor's ``5aXX`` service data is not mistaken for a lamp's.
    """
    expected = _mac_bytes(address) if address else None
    for uuid, payload in service_data.items():
        if not str(uuid).lower().startswith(SERVICE_DATA_PREFIX):
            continue
        data = bytes(payload)
        if len(data) < _MIN_LENGTH:
            continue
        if expected is not None and data[2:8] != expected:
            continue
        return AdvertInfo(
            product_id=data[8] << 8 | data[9],
            firmware_version=data[10],
            led_version=data[11],
        )
    return None
