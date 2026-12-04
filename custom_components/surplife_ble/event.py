"""An event entity for changes made at the light itself, its remote or the app."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import EXTERNAL_TYPES
from .coordinator import SurplifeConfigEntry, SurplifeCoordinator
from .entity import SurplifeEntity

# Events come from the coordinator; nothing is sent to the light.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SurplifeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the external change event entity."""
    async_add_entities([SurplifeExternalChange(entry.runtime_data.coordinator)])


class SurplifeExternalChange(SurplifeEntity, EventEntity):
    """Fires when the light turns on, off or changes without Home Assistant asking.

    The lamp reports only its new state, so its button, an IR or RF remote and the
    Surplife app can't be told apart.
    """

    _attr_translation_key = "external_change"
    _attr_event_types = list(EXTERNAL_TYPES)

    def __init__(self, coordinator: SurplifeCoordinator) -> None:
        super().__init__(coordinator, "_external_change")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_add_external_listener(self._async_fired))

    @callback
    def _async_fired(self, kind: str) -> None:
        self._trigger_event(kind)
        self.async_write_ha_state()
