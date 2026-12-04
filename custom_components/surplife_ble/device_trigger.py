"""Device triggers: the effect changing, and changes made at the light itself.

Home Assistant's light and media player triggers already cover turning on and
off, brightness, and the curtain screen playing or stopping. These add what
they can't see: which effect the light shows, and whether a change came from
outside Home Assistant (the light's button, a remote or the Surplife app).
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.device_automation import DEVICE_TRIGGER_BASE_SCHEMA
from homeassistant.components.homeassistant.triggers import event as event_trigger
from homeassistant.components.homeassistant.triggers import state as state_trigger
from homeassistant.const import (
    CONF_ATTRIBUTE,
    CONF_DEVICE_ID,
    CONF_DOMAIN,
    CONF_ENTITY_ID,
    CONF_EVENT_DATA,
    CONF_PLATFORM,
    CONF_TYPE,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.trigger import TriggerActionType, TriggerInfo
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, EVENT_EXTERNAL_CHANGE, EXTERNAL_TYPES

CONF_EFFECT = "effect"
EFFECT_CHANGED = "effect_changed"
# Device trigger type -> the bus event's type.
EXTERNAL_TRIGGERS = {f"external_{kind}": kind for kind in EXTERNAL_TYPES}

TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend(
    {
        vol.Required(CONF_TYPE): vol.In([EFFECT_CHANGED, *EXTERNAL_TRIGGERS]),
        vol.Optional(CONF_ENTITY_ID): cv.entity_id_or_uuid,
        vol.Optional(CONF_EFFECT): cv.string,
    }
)


def main_light(hass: HomeAssistant, device_id: str) -> er.RegistryEntry | None:
    """The device's main light entity (not a segment)."""
    registry = er.async_get(hass)
    for entry in er.async_entries_for_device(registry, device_id):
        if entry.platform == DOMAIN and entry.domain == "light" and entry.translation_key is None:
            return entry
    return None


def effect_list(hass: HomeAssistant, entity_id_or_uuid: str) -> list[str]:
    """The effects the light offers now, for the automation editor's picker."""
    entity_id = er.async_resolve_entity_id(er.async_get(hass), entity_id_or_uuid)
    state = hass.states.get(entity_id) if entity_id else None
    return list(state.attributes.get("effect_list") or []) if state else []


async def async_get_triggers(hass: HomeAssistant, device_id: str) -> list[dict[str, Any]]:
    """List the triggers of a light."""
    base = {CONF_PLATFORM: "device", CONF_DOMAIN: DOMAIN, CONF_DEVICE_ID: device_id}
    triggers = [{**base, CONF_TYPE: trigger} for trigger in EXTERNAL_TRIGGERS]
    if (light := main_light(hass, device_id)) is not None:
        triggers.append({**base, CONF_TYPE: EFFECT_CHANGED, CONF_ENTITY_ID: light.id})
    return triggers


async def async_get_trigger_capabilities(
    hass: HomeAssistant, config: ConfigType
) -> dict[str, vol.Schema]:
    """Let effect_changed name the effect to wait for."""
    if config[CONF_TYPE] != EFFECT_CHANGED:
        return {}
    effects = effect_list(hass, config[CONF_ENTITY_ID])
    return {
        "extra_fields": vol.Schema(
            {vol.Optional(CONF_EFFECT): vol.In(effects) if effects else cv.string}
        )
    }


async def async_attach_trigger(
    hass: HomeAssistant,
    config: ConfigType,
    action: TriggerActionType,
    trigger_info: TriggerInfo,
) -> CALLBACK_TYPE:
    """Attach a trigger."""
    if config[CONF_TYPE] == EFFECT_CHANGED:
        state_config: dict[str, Any] = {
            CONF_PLATFORM: "state",
            CONF_ENTITY_ID: config[CONF_ENTITY_ID],
            CONF_ATTRIBUTE: "effect",
        }
        if CONF_EFFECT in config:
            state_config[state_trigger.CONF_TO] = config[CONF_EFFECT]
        state_config = await state_trigger.async_validate_trigger_config(hass, state_config)
        return await state_trigger.async_attach_trigger(
            hass, state_config, action, trigger_info, platform_type="device"
        )
    event_config = event_trigger.TRIGGER_SCHEMA(
        {
            CONF_PLATFORM: "event",
            event_trigger.CONF_EVENT_TYPE: EVENT_EXTERNAL_CHANGE,
            CONF_EVENT_DATA: {
                CONF_DEVICE_ID: config[CONF_DEVICE_ID],
                CONF_TYPE: EXTERNAL_TRIGGERS[config[CONF_TYPE]],
            },
        }
    )
    return await event_trigger.async_attach_trigger(
        hass, event_config, action, trigger_info, platform_type="device"
    )
