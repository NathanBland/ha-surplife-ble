"""Active scans for the CLI: snapshots, ordering and lookup."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from custom_components.surplife_ble.core import scanner


def _seen(address: str, rssi: int, *, details: Any = None) -> tuple[BLEDevice, AdvertisementData]:
    device = BLEDevice(address, "IOTBT144", details)
    advertisement = AdvertisementData(
        local_name="IOTBT144",
        manufacturer_data={0x5A02: b"\x01\x02"},
        service_data={"00005A02-0000-1000-8000-00805F9B34FB": b"\xaa"},
        service_uuids=["0000FFF0-0000-1000-8000-00805F9B34FB"],
        tx_power=-4,
        rssi=rssi,
        platform_data=(),
    )
    return device, advertisement


@pytest.fixture
def scan(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    calls: dict[str, Any] = {
        "found": {
            "A": _seen("AA:AA:AA:AA:AA:AA", -80),
            "B": _seen("BB:BB:BB:BB:BB:BB", -40, details={"path": "/org/bluez"}),
        }
    }

    async def _discover(**kwargs: Any) -> dict[str, tuple[BLEDevice, AdvertisementData]]:
        calls["kwargs"] = kwargs
        return calls["found"]

    monkeypatch.setattr(scanner, "BleakScanner", SimpleNamespace(discover=_discover))
    return calls


def test_snapshot_is_json_safe_and_lower_case() -> None:
    snapshot = scanner.advertisement_snapshot(*_seen("AA:AA:AA:AA:AA:AA", -60))
    assert snapshot.identifier == "AA:AA:AA:AA:AA:AA"
    assert snapshot.service_uuids == ["0000fff0-0000-1000-8000-00805f9b34fb"]
    assert snapshot.manufacturer_data == {0x5A02: "0102"}
    assert snapshot.service_data == {"00005a02-0000-1000-8000-00805f9b34fb": "aa"}
    assert (snapshot.rssi, snapshot.tx_power) == (-60, -4)


async def test_discover_devices_scans_actively_and_sorts_by_signal(scan: dict) -> None:
    rows = await scanner.discover_devices(3)
    assert [row[2].identifier for row in rows] == ["BB:BB:BB:BB:BB:BB", "AA:AA:AA:AA:AA:AA"]
    assert scan["kwargs"] == {"timeout": 3, "return_adv": True, "scanning_mode": "active"}
    with pytest.raises(ValueError, match="positive"):
        await scanner.discover_devices(0)


async def test_find_device_matches_any_case_or_says_it_wasnt_found(scan: dict) -> None:
    device, advertisement = await scanner.find_device("bb:bb:bb:bb:bb:bb", scan_timeout=2)
    assert device.address == "BB:BB:BB:BB:BB:BB"
    assert advertisement is not None and advertisement.rssi == -40
    with pytest.raises(LookupError, match="not found during a 2s active scan"):
        await scanner.find_device("CC:CC:CC:CC:CC:CC", scan_timeout=2)


def test_bleak_details_only_when_the_backend_gives_them() -> None:
    plain, _ = _seen("AA:AA:AA:AA:AA:AA", -60)
    detailed, _ = _seen("AA:AA:AA:AA:AA:AA", -60, details={"path": "/org/bluez"})
    assert scanner.bleak_details(plain) == {}
    assert scanner.bleak_details(detailed) == {"repr": "{'path': '/org/bluez'}"}
