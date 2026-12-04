"""Effects, scenes and segment actions work with every segment light disabled.

Segment lights start disabled. None of these paths may depend on them: the main
light and the actions address segments by index through the coordinator.
"""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.surplife_ble.const import DOMAIN

from .conftest import setup

LIGHT = "light.floor_lamp"


def _e1(lamp: object, command: int) -> list[bytes]:
    return [data for _uuid, data, _ in lamp.writes if data[8:10] == bytes((0xE1, command))]


@pytest.fixture
async def loaded(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: object
) -> object:
    await setup(hass, entry)
    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, entry.entry_id)
    segments = [e for e in entries if "segment" in e.unique_id]
    assert segments and all(e.disabled_by for e in segments)
    assert not [s for s in hass.states.async_entity_ids("light") if "segment" in s]
    lamp.writes.clear()
    return lamp


@pytest.mark.parametrize("effect", ["Wave", "Rainbow", "Christmas 1"])
async def test_effects_work(hass: HomeAssistant, loaded: object, effect: str) -> None:
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": LIGHT, "effect": effect}, blocking=True
    )
    assert loaded.writes
    assert hass.states.get(LIGHT).attributes["effect"] == effect


async def test_scene_with_an_effect_works(hass: HomeAssistant, loaded: object) -> None:
    assert await async_setup_component(hass, "scene", {"scene": []})
    await hass.async_block_till_done()
    await hass.services.async_call(
        "scene",
        "apply",
        {"entities": {LIGHT: {"state": "on", "effect": "Wave"}}},
        blocking=True,
    )
    assert _e1(loaded, 0x01)
    assert hass.states.get(LIGHT).attributes["effect"] == "Wave"


async def test_segment_actions_work(hass: HomeAssistant, loaded: object) -> None:
    await hass.services.async_call(
        DOMAIN,
        "set_segments",
        {"entity_id": LIGHT, "colors": [[255, 0, 0], [0, 0, 255]]},
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN, "set_animation", {"entity_id": LIGHT, "effect": "Meteor"}, blocking=True
    )
    assert loaded.writes
    assert hass.states.get(LIGHT).attributes["effect"] == "Meteor"
