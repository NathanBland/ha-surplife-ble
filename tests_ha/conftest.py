"""Fixtures for tests that run inside Home Assistant (pytest-homeassistant-custom-component).

Bluetooth is faked at two points: Home Assistant's BLEDevice lookup, and the
connection helper, which returns the fake IOTBT lamp from tests/test_client.py.
"""

from __future__ import annotations

import sys
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from bleak.backends.device import BLEDevice
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from test_client import FakeIotbtBleakClient  # noqa: E402

from custom_components.surplife_ble.const import DOMAIN  # noqa: E402
from custom_components.surplife_ble.core.client import LightClient  # noqa: E402

ADDRESS = "08:65:F0:96:30:4F"
BLE_DEVICE = BLEDevice(ADDRESS, "IOTBT437", None)


@pytest.fixture(autouse=True, scope="session")
def no_bluez_history() -> Generator[None]:
    """The plugin fakes a Linux adapter; on macOS reading BlueZ history fails, so stub it."""
    with patch("bluetooth_adapters.systems.linux.LinuxAdapters.history", {}):
        yield


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    return None


@pytest.fixture(autouse=True)
def auto_enable_bluetooth(enable_bluetooth: None) -> None:
    return None


@pytest.fixture
def ble_route() -> Generator[dict[str, BLEDevice | None]]:
    """What Home Assistant's Bluetooth stack returns for the light's address."""
    route: dict[str, BLEDevice | None] = {"connectable": BLE_DEVICE, "passive": BLE_DEVICE}

    def _lookup(_hass: Any, address: str, connectable: bool = True) -> BLEDevice | None:
        if address.upper() != ADDRESS:
            return None
        return route["connectable" if connectable else "passive"]

    with patch("homeassistant.components.bluetooth.async_ble_device_from_address", _lookup):
        yield route


@pytest.fixture
def lamp(monkeypatch: pytest.MonkeyPatch) -> Generator[FakeIotbtBleakClient]:
    """The fake lamp every connection reaches. It answers at once, so waits are short."""
    for method in (LightClient.probe, LightClient.query_state, LightClient.query_strip_profile):
        monkeypatch.setitem(method.__kwdefaults__, "response_timeout", 0.05)
    fake = FakeIotbtBleakClient()

    async def _connect(*_args: Any, **_kwargs: Any) -> FakeIotbtBleakClient:
        return fake

    with (
        patch("custom_components.surplife_ble.coordinator.establish_connection", _connect),
        patch("bleak_retry_connector.establish_connection", _connect),
    ):
        yield fake


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Floor lamp",
        unique_id=ADDRESS,
        data={CONF_ADDRESS: ADDRESS},
    )
    config_entry.add_to_hass(hass)
    return config_entry


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
