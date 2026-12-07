"""Setting up, unloading and removing a light."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.surplife_ble import async_remove_config_entry_device
from custom_components.surplife_ble.const import DOMAIN
from custom_components.surplife_ble.diagnostics import async_get_config_entry_diagnostics

from .conftest import ADDRESS, setup


async def test_setup_registers_actions_and_entities(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: object
) -> None:
    await setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.services.has_service(DOMAIN, "set_animation")
    assert hass.states.get("light.floor_lamp") is not None

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_retries_without_a_connectable_route(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: object
) -> None:
    ble_route["connectable"] = None
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.reason and ADDRESS in entry.reason


async def test_segment_lights_start_disabled(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: object
) -> None:
    await setup(hass, entry)
    registry = er.async_get(hass)
    segments = [
        e
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        if "segment" in e.unique_id
    ]
    assert segments
    assert all(e.disabled_by is er.RegistryEntryDisabler.INTEGRATION for e in segments)


async def test_only_devices_of_other_addresses_can_be_removed(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: Any
) -> None:
    await setup(hass, entry)
    devices = dr.async_get(hass)
    light = devices.async_get_device(identifiers={(DOMAIN, ADDRESS)})
    stale = devices.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "AA:BB:CC:DD:EE:FF")}
    )
    assert light is not None
    assert not await async_remove_config_entry_device(hass, entry, light)
    assert await async_remove_config_entry_device(hass, entry, stale)


async def test_diagnostics_leave_out_the_address_and_name(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: Any
) -> None:
    await setup(hass, entry)
    data = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(data)
    assert ADDRESS not in text and ADDRESS.lower() not in text
    assert "Floor lamp" not in text
    assert data["entry"]["address"] == "**REDACTED**"
    assert data["connected"] in (True, False)
    assert data["state"]["power"] is not None


async def test_diagnostics_work_while_setup_waits_for_the_light(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: object
) -> None:
    ble_route["connectable"] = None
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY

    data = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(data)
    assert ADDRESS not in text and ADDRESS.lower() not in text
    assert "Floor lamp" not in text
    assert data["setup_state"] == ConfigEntryState.SETUP_RETRY.value
    assert "**REDACTED**" in data["setup_error"]
    assert "state" not in data


async def test_bluetooth_callbacks_and_option_updates_reach_the_coordinator(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: object
) -> None:
    callbacks: dict[str, Any] = {}

    def _register(_hass: Any, callback: Any, *_args: Any) -> Any:
        callbacks["advert"] = callback
        return lambda: None

    def _track(_hass: Any, callback: Any, *_args: Any, **_kwargs: Any) -> Any:
        callbacks["gone"] = callback
        return lambda: None

    with (
        patch("homeassistant.components.bluetooth.async_register_callback", _register),
        patch("homeassistant.components.bluetooth.async_track_unavailable", _track),
    ):
        await setup(hass, entry)
    coordinator = entry.runtime_data.coordinator

    with patch.object(coordinator, "async_set_ble_device") as set_device:
        info = SimpleNamespace(device=object(), advertisement=object())
        callbacks["advert"](info, None)
    set_device.assert_called_once_with(info.device, info.advertisement)

    callbacks["gone"](None)
    assert coordinator._ble_visible is False

    hass.config_entries.async_update_entry(
        entry, options={"disconnect_delay": 0, "idle_poll_interval": 7}
    )
    await hass.async_block_till_done()
    assert coordinator._disconnect_delay == 0
    assert coordinator._idle_poll_minutes == 7


async def test_device_lookup_uses_the_newer_registry_call_when_present(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: Any
) -> None:
    from custom_components.surplife_ble.device import async_get_light_device

    await setup(hass, entry)
    registry = dr.async_get(hass)
    light = registry.async_get_device(identifiers={(DOMAIN, ADDRESS)})
    assert light is not None
    assert async_get_light_device(hass, ADDRESS, entry.entry_id) == light

    calls: list[tuple[tuple[str, str], str]] = []

    def by_identifier(identifier: tuple[str, str], config_entry_id: str) -> dr.DeviceEntry:
        calls.append((identifier, config_entry_id))
        return light

    with patch.object(registry, "async_get_device_by_identifier", by_identifier, create=True):
        assert async_get_light_device(hass, ADDRESS, entry.entry_id) is light
    assert calls == [((DOMAIN, ADDRESS), entry.entry_id)]
