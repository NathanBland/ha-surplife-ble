"""Repair issues: raised while their cause lasts, deleted once it's gone."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from bleak.backends.scanner import AdvertisementData
from bleak_retry_connector import BleakOutOfConnectionSlotsError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.surplife_ble.const import DOMAIN

from .conftest import ADDRESS, BLE_DEVICE, setup

UUID = "00005a02-0000-1000-8000-00805f9b34fb"


def _issue(hass: HomeAssistant, key: str, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"{key}_{entry.entry_id}")


def _advert(product_id: int) -> AdvertisementData:
    mac = bytes.fromhex(ADDRESS.replace(":", ""))
    payload = b"\x56\x07" + mac + product_id.to_bytes(2, "big") + b"\x5f\x0b\x01\x0d"
    return AdvertisementData(
        local_name="IOTBT437",
        manufacturer_data={},
        service_data={UUID: payload},
        service_uuids=[],
        tx_power=None,
        rssi=-60,
        platform_data=(),
    )


async def _retry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_no_connectable_scanner_then_passive_only_then_fixed(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: Any
) -> None:
    ble_route["connectable"] = None
    with patch("homeassistant.components.bluetooth.async_scanner_count", return_value=0):
        await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    issue = _issue(hass, "no_connectable_scanner", entry)
    assert issue is not None and not issue.is_fixable
    assert issue.translation_placeholders == {"name": "Floor lamp"}
    assert issue.learn_more_url and issue.learn_more_url.endswith("#troubleshooting")

    # A proxy appears, but a passive one hears the lamp.
    with patch("homeassistant.components.bluetooth.async_scanner_count", return_value=1):
        await _retry(hass, entry)
    assert _issue(hass, "no_connectable_scanner", entry) is None
    assert _issue(hass, "no_connectable_route", entry) is not None

    # Nobody hears it at all: no route issue to act on.
    ble_route["passive"] = None
    with patch("homeassistant.components.bluetooth.async_scanner_count", return_value=1):
        await _retry(hass, entry)
    assert _issue(hass, "no_connectable_route", entry) is None

    ble_route["connectable"] = ble_route["passive"] = BLE_DEVICE
    with patch("homeassistant.components.bluetooth.async_scanner_count", return_value=1):
        await _retry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert not ir.async_get(hass).issues
    await hass.config_entries.async_unload(entry.entry_id)


async def test_out_of_connection_slots_until_a_connection_works(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: Any
) -> None:
    full = [True]

    async def _connect(*_args: Any, **_kwargs: Any) -> Any:
        if full[0]:
            raise BleakOutOfConnectionSlotsError("no slots")
        return lamp

    with patch("custom_components.surplife_ble.coordinator.establish_connection", _connect):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        issue = _issue(hass, "out_of_connection_slots", entry)
        assert issue is not None and issue.severity is ir.IssueSeverity.WARNING

        full[0] = False
        await _retry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert _issue(hass, "out_of_connection_slots", entry) is None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_unknown_product_raises_an_issue_and_removal_clears_it(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: Any
) -> None:
    await setup(hass, entry)
    coordinator = entry.runtime_data.coordinator
    coordinator.async_set_ble_device(BLE_DEVICE, _advert(0x7777))
    issue = _issue(hass, "unsupported_product", entry)
    assert issue is not None
    assert issue.translation_placeholders == {
        "name": "Floor lamp",
        "product_id": "0x7777",
        "version": "BT.5F.7777.0B",
    }
    # A known product (170, or 194 for 0x00C2 curtain) clears it.
    coordinator.async_set_ble_device(BLE_DEVICE, _advert(170))
    assert _issue(hass, "unsupported_product", entry) is None
    coordinator.async_set_ble_device(BLE_DEVICE, _advert(0x00C2))
    assert _issue(hass, "unsupported_product", entry) is None

    coordinator.async_set_ble_device(BLE_DEVICE, _advert(0x7777))
    await hass.config_entries.async_remove(entry.entry_id)
    assert _issue(hass, "unsupported_product", entry) is None
