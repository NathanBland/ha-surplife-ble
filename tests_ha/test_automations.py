"""Device triggers, the device condition and the event entity, inside Home Assistant."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.components import automation
from homeassistant.components.device_automation import DeviceAutomationType
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_get_device_automation_capabilities,
    async_get_device_automations,
    async_mock_service,
)

from custom_components.surplife_ble import device_condition, device_trigger
from custom_components.surplife_ble.const import DOMAIN

from .conftest import ADDRESS, setup


@pytest.fixture
async def device_id(hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: Any) -> str:
    await setup(hass, entry)
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, ADDRESS)})
    assert device is not None
    return device.id


@pytest.fixture
def calls(hass: HomeAssistant) -> list[ServiceCall]:
    return async_mock_service(hass, "test", "automation")


def _push(
    lamp: Any, entry: MockConfigEntry, power: bool | None = None, byte: int | None = None
) -> None:
    """The lamp sends a new state on its own, as after a remote press."""
    coordinator = entry.runtime_data.coordinator
    coordinator._push_quiet_until = 0.0
    state = bytearray(lamp.state)
    if power is not None:
        state[6] = 0x23 if power else 0x24
    if byte is not None:
        state[8] = byte
    lamp.state = bytes(state)
    lamp.callbacks[lamp.notify.uuid](lamp.notify, bytearray(state))


async def _automation(hass: HomeAssistant, trigger: dict, condition: list | None = None) -> None:
    assert await async_setup_component(
        hass,
        automation.DOMAIN,
        {
            automation.DOMAIN: {
                "trigger": trigger,
                "condition": condition or [],
                "action": {
                    "service": "test.automation",
                    "data_template": {"type": "{{ trigger.platform }}"},
                },
            }
        },
    )
    await hass.async_block_till_done()


async def test_the_light_lists_its_triggers_and_condition(
    hass: HomeAssistant, device_id: str
) -> None:
    triggers = await async_get_device_automations(hass, DeviceAutomationType.TRIGGER, device_id)
    ours = {t["type"] for t in triggers if t["domain"] == DOMAIN}
    assert ours == {
        "effect_changed",
        "external_turned_on",
        "external_turned_off",
        "external_changed",
    }
    effect_changed = next(t for t in triggers if t["type"] == "effect_changed")
    capabilities = await async_get_device_automation_capabilities(
        hass, DeviceAutomationType.TRIGGER, effect_changed
    )
    effect_field = capabilities["extra_fields"][0]
    assert effect_field["name"] == "effect"
    assert "Wave" in [value for value, _label in effect_field["options"]]
    external = next(t for t in triggers if t["type"] == "external_changed")
    assert await device_trigger.async_get_trigger_capabilities(hass, external) == {}

    conditions = await async_get_device_automations(hass, DeviceAutomationType.CONDITION, device_id)
    effect_is = next(c for c in conditions if c["domain"] == DOMAIN)
    assert effect_is["type"] == "effect_is"
    capabilities = await async_get_device_automation_capabilities(
        hass, DeviceAutomationType.CONDITION, effect_is
    )
    assert capabilities["extra_fields"][0]["name"] == "effect"


async def test_external_changes_fire_triggers_and_the_event_entity(
    hass: HomeAssistant, entry: MockConfigEntry, device_id: str, lamp: Any, calls: list
) -> None:
    base = {"platform": "device", "domain": DOMAIN, "device_id": device_id}
    assert await async_setup_component(
        hass,
        automation.DOMAIN,
        {
            automation.DOMAIN: [
                {
                    "trigger": {**base, "type": kind},
                    "action": {"service": "test.automation", "data": {"kind": kind}},
                }
                for kind in ("external_turned_off", "external_turned_on", "external_changed")
            ]
        },
    )
    await hass.async_block_till_done()

    _push(lamp, entry, power=False)
    await hass.async_block_till_done()
    _push(lamp, entry, power=True)
    await hass.async_block_till_done()
    _push(lamp, entry, byte=0x26)
    await hass.async_block_till_done()
    assert [call.data["kind"] for call in calls] == [
        "external_turned_off",
        "external_turned_on",
        "external_changed",
    ]
    event = hass.states.get("event.floor_lamp_external_change")
    assert event is not None and event.attributes["event_type"] == "changed"

    # A state Home Assistant already has fires nothing.
    lamp.callbacks[lamp.notify.uuid](lamp.notify, bytearray(lamp.state))
    await hass.async_block_till_done()
    assert len(calls) == 3


async def test_effect_changed_trigger_and_effect_is_condition(
    hass: HomeAssistant, device_id: str, calls: list
) -> None:
    triggers = await async_get_device_automations(hass, DeviceAutomationType.TRIGGER, device_id)
    light_id = next(t for t in triggers if t["type"] == "effect_changed")["entity_id"]
    base = {"domain": DOMAIN, "device_id": device_id, "entity_id": light_id}
    assert await async_setup_component(
        hass,
        automation.DOMAIN,
        {
            automation.DOMAIN: [
                {
                    "trigger": {**base, "platform": "device", "type": "effect_changed"},
                    "action": {"service": "test.automation", "data": {"which": "any"}},
                },
                {
                    "trigger": {
                        **base,
                        "platform": "device",
                        "type": "effect_changed",
                        "effect": "Wave",
                    },
                    "condition": [
                        {**base, "condition": "device", "type": "effect_is", "effect": "Wave"}
                    ],
                    "action": {"service": "test.automation", "data": {"which": "wave"}},
                },
            ]
        },
    )
    await hass.async_block_till_done()

    await hass.services.async_call(
        "light", "turn_on", {"entity_id": "light.floor_lamp", "effect": "Rainbow"}, blocking=True
    )
    await hass.async_block_till_done()
    assert [call.data["which"] for call in calls] == ["any"]
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": "light.floor_lamp", "effect": "Wave"}, blocking=True
    )
    await hass.async_block_till_done()
    assert sorted(call.data["which"] for call in calls) == ["any", "any", "wave"]


async def test_condition_checks_the_current_effect(hass: HomeAssistant, device_id: str) -> None:
    checker = device_condition.async_condition_from_config(
        hass,
        {
            "condition": "device",
            "domain": DOMAIN,
            "device_id": device_id,
            "entity_id": "light.floor_lamp",
            "type": "effect_is",
            "effect": "Wave",
        },
    )
    assert not checker(hass)
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": "light.floor_lamp", "effect": "Wave"}, blocking=True
    )
    assert checker(hass)
    # A light that isn't there is never showing anything.
    missing = device_condition.async_condition_from_config(
        hass,
        {
            "condition": "device",
            "domain": DOMAIN,
            "device_id": device_id,
            "entity_id": "light.nowhere",
            "type": "effect_is",
            "effect": "Wave",
        },
    )
    assert not missing(hass)


async def test_a_device_without_a_light_has_no_effect_automations(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "AA:BB:CC:DD:EE:FF")}
    )
    triggers = await device_trigger.async_get_triggers(hass, device.id)
    assert {t["type"] for t in triggers} == set(device_trigger.EXTERNAL_TRIGGERS)
    assert await device_condition.async_get_conditions(hass, device.id) == []
    # Without a state, the editor asks for the effect as free text.
    capabilities = await device_condition.async_get_condition_capabilities(
        hass, {"entity_id": "light.nowhere"}
    )
    assert capabilities["extra_fields"]({"effect": "Mine"}) == {"effect": "Mine"}


async def test_a_poll_that_finds_the_power_flipped_fires_a_trigger(
    hass: HomeAssistant, entry: MockConfigEntry, device_id: str, lamp: Any, calls: list
) -> None:
    base = {"platform": "device", "domain": DOMAIN, "device_id": device_id}
    assert await async_setup_component(
        hass,
        automation.DOMAIN,
        {
            automation.DOMAIN: [
                {
                    "trigger": {**base, "type": kind},
                    "condition": {
                        "condition": "state",
                        "entity_id": "light.floor_lamp",
                        "state": "off" if kind.endswith("off") else "on",
                    },
                    "action": {"service": "test.automation", "data": {"kind": kind}},
                }
                for kind in ("external_turned_off", "external_turned_on")
            ]
        },
    )
    await hass.async_block_till_done()
    coordinator = entry.runtime_data.coordinator

    # Switched off while Home Assistant wasn't connected; the next poll sees it.
    state = bytearray(lamp.state)
    state[6] = 0x24
    lamp.state = bytes(state)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    await hass.async_block_till_done()
    # The condition passing shows the light's state was stored before the trigger fired.
    assert [call.data["kind"] for call in calls] == ["external_turned_off"]

    # Home Assistant's own command, then a poll: nothing external happened.
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": "light.floor_lamp"}, blocking=True
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert len(calls) == 1
