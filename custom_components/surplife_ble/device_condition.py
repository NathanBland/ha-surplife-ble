"""Device condition: the light shows a given effect.

Home Assistant's light conditions cover on, off and brightness; this adds the
effect, scene or mood that is playing.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.const import (
    CONF_CONDITION,
    CONF_DEVICE_ID,
    CONF_DOMAIN,
    CONF_ENTITY_ID,
    CONF_TYPE,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import condition
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.config_validation import DEVICE_CONDITION_BASE_SCHEMA
from homeassistant.helpers.typing import ConfigType, TemplateVarsType

from .const import DOMAIN
from .device_trigger import CONF_EFFECT, effect_list, main_light

EFFECT_IS = "effect_is"

CONDITION_SCHEMA = DEVICE_CONDITION_BASE_SCHEMA.extend(
    {
        vol.Required(CONF_TYPE): vol.In([EFFECT_IS]),
        vol.Required(CONF_ENTITY_ID): cv.entity_id_or_uuid,
        vol.Required(CONF_EFFECT): cv.string,
    }
)


async def async_get_conditions(hass: HomeAssistant, device_id: str) -> list[dict[str, Any]]:
    """List the conditions of a light."""
    if (light := main_light(hass, device_id)) is None:
        return []
    return [
        {
            CONF_CONDITION: "device",
            CONF_DEVICE_ID: device_id,
            CONF_DOMAIN: DOMAIN,
            CONF_ENTITY_ID: light.id,
            CONF_TYPE: EFFECT_IS,
        }
    ]


async def async_get_condition_capabilities(
    hass: HomeAssistant, config: ConfigType
) -> dict[str, vol.Schema]:
    """Ask for the effect, from the light's list when it has one."""
    effects = effect_list(hass, config[CONF_ENTITY_ID])
    return {
        "extra_fields": vol.Schema(
            {vol.Required(CONF_EFFECT): vol.In(effects) if effects else cv.string}
        )
    }


@callback
def async_condition_from_config(
    hass: HomeAssistant, config: ConfigType
) -> condition.ConditionCheckerType:
    """Check the light's effect attribute."""
    entity_id = er.async_resolve_entity_id(er.async_get(hass), config[CONF_ENTITY_ID])
    effect = config[CONF_EFFECT]

    def test_effect(hass: HomeAssistant, variables: TemplateVarsType = None) -> bool:
        state = hass.states.get(entity_id) if entity_id else None
        return state is not None and state.attributes.get("effect") == effect

    return test_effect
