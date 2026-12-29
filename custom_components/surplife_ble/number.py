"""Animation speed slider for IOTBT curtains and Matrix panels."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SurplifeConfigEntry, SurplifeCoordinator
from .entity import SurplifeEntity
from .errors import command_error

# Every command goes over the light's one Bluetooth link.
PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SurplifeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the speed slider once the curtain or Matrix device is resolved."""
    coordinator = entry.runtime_data.coordinator
    added = False

    @callback
    def _async_add_if_curtain() -> None:
        nonlocal added
        if not added and coordinator.is_matrix:
            added = True
            async_add_entities([SurplifeMatrixSpeed(coordinator)])
        elif not added and coordinator.is_curtain:
            added = True
            async_add_entities([SurplifeAnimationSpeed(coordinator)])

    entry.async_on_unload(coordinator.async_add_listener(_async_add_if_curtain))
    _async_add_if_curtain()


class SurplifeMatrixSpeed(SurplifeEntity, NumberEntity):
    """Matrix GIF speed from 1 (slow) to 100 (fast)."""

    _attr_translation_key = "animation_speed"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 1
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: SurplifeCoordinator) -> None:
        super().__init__(coordinator, "_animation_speed")
        self._attr_native_value = float(coordinator.matrix_speed)

    async def async_set_native_value(self, value: float) -> None:
        try:
            await self.coordinator.async_set_matrix_speed(round(value))
        except (RuntimeError, ValueError, OSError, TimeoutError) as err:
            raise command_error(err) from err

    @callback
    def _handle_coordinator_update(self) -> None:
        self._attr_native_value = float(self.coordinator.matrix_speed)
        self.async_write_ha_state()


class SurplifeAnimationSpeed(SurplifeEntity, NumberEntity):
    """Speed of the uploaded animation, 1 (slow) to 100 (very fast).

    It shows EA 81 byte 9 while the animation plays, and the last speed seen or set
    otherwise. Setting it plays the stored animation at that speed (``E2 09``).
    """

    _attr_translation_key = "animation_speed"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 1
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: SurplifeCoordinator) -> None:
        super().__init__(coordinator, "_animation_speed")
        self._attr_native_value = float(coordinator.animation_speed)

    async def async_set_native_value(self, value: float) -> None:
        try:
            await self.coordinator.async_play_animation(speed=round(value))
        except (RuntimeError, ValueError, OSError, TimeoutError) as err:
            raise command_error(err) from err

    @callback
    def _handle_coordinator_update(self) -> None:
        self._attr_native_value = float(self.coordinator.animation_speed)
        self.async_write_ha_state()
