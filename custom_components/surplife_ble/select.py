"""Clock and bundled-animation selectors for Surplife Matrix panels.

Bundled animations are from dsalaj/surplife-matrix-ble (MIT, Copyright (c) 2026 Darjan Salaj).
"""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import MATRIX_CLOCK_STYLES
from .coordinator import SurplifeConfigEntry, SurplifeCoordinator
from .entity import SurplifeEntity
from .errors import command_error

# Every command goes over the panel's one Bluetooth link.
PARALLEL_UPDATES = 1
MATRIX_ANIMATIONS = {
    "Ambient cyberpunk": "ambient_cyberpunk.gif",
    "CYBE glitch": "cybe_glitch.gif",
    "Test rainbow": "test_rainbow.gif",
    "Wobble rainbow": "wobble_rainbow.gif",
    "Game of Life": "game_of_life.gif",
    "Inferno": "inferno.gif",
    "Plasma Dream": "plasma.gif",
    "Digital Rain": "digital_rain.gif",
    "Warp Starfield": "warp_starfield.gif",
    "Neon Tunnel": "neon_tunnel.gif",
    "Aurora": "aurora.gif",
    "Fireworks": "fireworks.gif",
    "Synthwave Grid": "synthwave_grid.gif",
    "Equalizer": "equalizer.gif",
    "Lava Lamp": "lava_lamp.gif",
}
_ANIMATION_DIR = Path(__file__).resolve().parent / "matrix_animations"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SurplifeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the clock selector once the device is known to be a Matrix panel."""
    coordinator = entry.runtime_data.coordinator
    added = False

    @callback
    def _async_add_if_matrix() -> None:
        nonlocal added
        if not added and coordinator.is_matrix:
            added = True
            async_add_entities(
                [
                    SurplifeMatrixClock(coordinator),
                    SurplifeMatrixAnimation(coordinator),
                ]
            )

    entry.async_on_unload(coordinator.async_add_listener(_async_add_if_matrix))
    _async_add_if_matrix()


class SurplifeMatrixClock(SurplifeEntity, SelectEntity):
    """Choose one of the panel's eight firmware clock styles."""

    _attr_translation_key = "matrix_clock"
    _attr_options = [str(style) for style in MATRIX_CLOCK_STYLES]

    def __init__(self, coordinator: SurplifeCoordinator) -> None:
        super().__init__(coordinator, "_matrix_clock")
        style = coordinator.matrix_clock_style
        self._attr_current_option = None if style is None else str(style)

    async def async_select_option(self, option: str) -> None:
        try:
            style = int(option)
        except ValueError as err:
            raise command_error(ValueError(f"unknown clock style {option!r}")) from err
        try:
            await self.coordinator.async_set_matrix_clock(style)
        except (RuntimeError, ValueError, OSError, TimeoutError) as err:
            raise command_error(err) from err

    @callback
    def _handle_coordinator_update(self) -> None:
        style = self.coordinator.matrix_clock_style
        self._attr_current_option = None if style is None else str(style)
        self.async_write_ha_state()


class SurplifeMatrixAnimation(SurplifeEntity, SelectEntity):
    """Play one of the bundled animations from dsalaj/surplife-matrix-ble."""

    _attr_translation_key = "matrix_animation"
    _attr_options = list(MATRIX_ANIMATIONS)

    def __init__(self, coordinator: SurplifeCoordinator) -> None:
        super().__init__(coordinator, "_matrix_animation")
        self._sync_option()

    def _sync_option(self) -> None:
        title = self.coordinator.matrix_media_title
        self._attr_current_option = (
            title if self.coordinator.matrix_media_active and title in MATRIX_ANIMATIONS else None
        )

    async def async_select_option(self, option: str) -> None:
        filename = MATRIX_ANIMATIONS.get(option)
        if filename is None:
            raise command_error(ValueError(f"unknown bundled animation {option!r}"))
        try:
            data = await self.hass.async_add_executor_job((_ANIMATION_DIR / filename).read_bytes)
            await self.coordinator.async_upload_matrix_media(data, option)
        except (RuntimeError, ValueError, OSError, TimeoutError) as err:
            raise command_error(err) from err

    @callback
    def _handle_coordinator_update(self) -> None:
        self._sync_option()
        self.async_write_ha_state()
