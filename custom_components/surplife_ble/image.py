"""Screen preview image for the IOTBT curtain."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.image import ImageEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SurplifeConfigEntry, SurplifeCoordinator
from .entity import SurplifeEntity

# Read-only: the picture comes from the coordinator, never from the light.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SurplifeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the preview once the device is resolved as an IOTBT curtain."""
    coordinator = entry.runtime_data.coordinator
    added = False

    @callback
    def _async_add_if_curtain() -> None:
        nonlocal added
        if not added and coordinator.is_curtain:
            added = True
            async_add_entities([SurplifeScreenPreview(hass, coordinator)])

    entry.async_on_unload(coordinator.async_add_listener(_async_add_if_curtain))
    _async_add_if_curtain()


class SurplifeScreenPreview(SurplifeEntity, ImageEntity):
    """A PNG of the first frame of the last uploaded animation.

    It is kept in memory, so it is empty after Home Assistant restarts until the next upload.
    """

    _attr_translation_key = "screen_preview"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_content_type = "image/png"

    def __init__(self, hass: HomeAssistant, coordinator: SurplifeCoordinator) -> None:
        SurplifeEntity.__init__(self, coordinator, "_screen_preview")
        ImageEntity.__init__(self, hass)
        self._attr_image_last_updated: datetime | None = coordinator.preview_updated

    async def async_image(self) -> bytes | None:
        return self.coordinator.preview_png

    @callback
    def _handle_coordinator_update(self) -> None:
        updated = self.coordinator.preview_updated
        if updated != self._attr_image_last_updated:
            self._attr_image_last_updated = updated
        self.async_write_ha_state()
