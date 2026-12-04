"""Setting up, unloading and removing a light."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.surplife_ble.const import DOMAIN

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
