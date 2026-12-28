"""Light entity for a verified Surplife BLE device."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any, cast

import voluptuous as vol
from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ATTR_WHITE,
    EFFECT_OFF,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.components.light import (
    DOMAIN as LIGHT_DOMAIN,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import service
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import animation
from .const import DOMAIN
from .coordinator import SurplifeConfigEntry, SurplifeCoordinator
from .core import curtain_c2
from .core.animations import ANIMATION_NAMES, DIRECTIONS, AnimationCommand
from .core.library import (
    KIND_ANIMATION,
    KIND_FRAMES,
    KIND_PIXELS,
    KIND_SEGMENTS,
    FrameOptions,
    LibraryEntry,
    LibraryError,
    animation_from_params,
    animation_params,
    pixels_from_params,
    pixels_params,
    segments_from_params,
    segments_params,
)
from .core.models import LightState
from .core.moods import MOOD_NAMES, mood_named
from .core.pixels import DEFAULT_DENSITY, DEFAULT_SPEED, PIXEL_MODES, PixelCommand
from .core.presets import PRESET_NAMES, matching_preset
from .core.products import MAX_CURTAIN_FRAMES, product_for
from .core.protocol import IOTBT_PLAYLIST_MAX_STEPS
from .core.star_shows import SHOW_NAMES, STAR_PRODUCT_ID
from .entity import SurplifeEntity
from .errors import command_error, invalid

SERVICE_SET_SEGMENTS = "set_segments"
SERVICE_SET_ANIMATION = "set_animation"
ATTR_COLORS = "colors"
ATTR_BACKGROUND_COLOR = "background_color"
ATTR_SPEED = "speed"
ATTR_DENSITY = "density"
ATTR_DIRECTION = "direction"
SERVICE_UPLOAD_ANIMATION = "upload_animation"
SERVICE_PLAY_ANIMATION = "play_animation"
ATTR_PATH = "path"
ATTR_URL = "url"
ATTR_MODE = "mode"
ATTR_CONTROLLER_SIDE = "controller_side"
ATTR_FLIP = "flip"
ATTR_MAX_FRAMES = "max_frames"
ATTR_RESAMPLE = "resample"
SERVICE_SAVE_EFFECT = "save_effect"
SERVICE_DELETE_EFFECT = "delete_effect"
SERVICE_PLAY_EFFECT = "play_effect"
SERVICE_SET_PIXELS = "set_pixels"
SERVICE_PLAY_PLAYLIST = "play_playlist"
ATTR_STEPS = "steps"
ATTR_DURATION = "duration"
ATTR_NAME = "name"
ATTR_SOURCE = "source"
ATTR_FORCE_UPLOAD = "force_upload"
# Upload options a saved curtain picture keeps (FrameOptions field names).
_FRAME_FIELDS = (
    ATTR_SPEED,
    ATTR_BRIGHTNESS,
    ATTR_MODE,
    ATTR_MAX_FRAMES,
    ATTR_RESAMPLE,
    ATTR_CONTROLLER_SIDE,
    ATTR_FLIP,
)

_RGB = vol.All(
    vol.ExactSequence((cv.byte, cv.byte, cv.byte)),
    lambda value: tuple(int(part) for part in value),
)
SET_SEGMENTS_SCHEMA = {
    vol.Required(ATTR_COLORS): vol.All(cv.ensure_list, vol.Length(min=1, max=255), [_RGB]),
    vol.Optional(ATTR_BRIGHTNESS): vol.All(vol.Coerce(int), vol.Range(min=1, max=255)),
}

_PERCENT = vol.All(vol.Coerce(int), vol.Range(min=0, max=100))
SET_ANIMATION_SCHEMA = {
    vol.Required(ATTR_EFFECT): vol.In(ANIMATION_NAMES),
    vol.Optional(ATTR_SPEED): _PERCENT,
    vol.Optional(ATTR_DENSITY): _PERCENT,
    vol.Optional(ATTR_DIRECTION): vol.In(list(DIRECTIONS)),
    vol.Optional(ATTR_COLORS): vol.All(cv.ensure_list, vol.Length(min=1, max=16), [_RGB]),
    vol.Optional(ATTR_BACKGROUND_COLOR): _RGB,
    vol.Optional(ATTR_BRIGHTNESS): vol.All(vol.Coerce(int), vol.Range(min=1, max=255)),
}

_PLAY_PERCENT = vol.All(vol.Coerce(int), vol.Range(min=1, max=100))
PLAY_ANIMATION_SCHEMA = {
    vol.Optional(ATTR_MODE, default=curtain_c2.DEFAULT_PLAY_MODE): vol.All(
        vol.Coerce(int), vol.Range(min=0, max=255)
    ),
    vol.Optional(ATTR_SPEED, default=50): _PLAY_PERCENT,
    vol.Optional(ATTR_BRIGHTNESS, default=100): _PLAY_PERCENT,
}
UPLOAD_ANIMATION_SCHEMA = {
    vol.Optional(ATTR_PATH): cv.string,
    vol.Optional(ATTR_URL): cv.string,
    **PLAY_ANIMATION_SCHEMA,
    # No defaults: when a field is missing, the options of the config entry apply.
    vol.Optional(ATTR_CONTROLLER_SIDE): vol.In(list(curtain_c2.CONTROLLER_SIDES)),
    vol.Optional(ATTR_FLIP): cv.boolean,
    vol.Optional(ATTR_MAX_FRAMES): vol.All(
        vol.Coerce(int), vol.Range(min=1, max=MAX_CURTAIN_FRAMES)
    ),
    vol.Optional(ATTR_RESAMPLE, default="box"): vol.In(["nearest", "box", "lanczos"]),
    vol.Optional(ATTR_FORCE_UPLOAD, default=False): cv.boolean,
}

SAVE_EFFECT_SCHEMA = {
    vol.Required(ATTR_NAME): cv.string,
    # Curtain only: a picture (local path, http(s) URL or media-source ID) to save.
    vol.Optional(ATTR_SOURCE): cv.string,
    vol.Optional(ATTR_SPEED): _PLAY_PERCENT,
    vol.Optional(ATTR_BRIGHTNESS): _PLAY_PERCENT,
    vol.Optional(ATTR_MODE): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
    vol.Optional(ATTR_CONTROLLER_SIDE): vol.In(list(curtain_c2.CONTROLLER_SIDES)),
    vol.Optional(ATTR_FLIP): cv.boolean,
    vol.Optional(ATTR_MAX_FRAMES): vol.All(
        vol.Coerce(int), vol.Range(min=1, max=MAX_CURTAIN_FRAMES)
    ),
    vol.Optional(ATTR_RESAMPLE): vol.In(["nearest", "box", "lanczos"]),
}
SET_PIXELS_SCHEMA = {
    vol.Required(ATTR_COLORS): vol.All(cv.ensure_list, vol.Length(min=1, max=255), [_RGB]),
    vol.Optional(ATTR_MODE, default="static"): vol.In(list(PIXEL_MODES)),
    vol.Optional(ATTR_DIRECTION, default="right"): vol.In(["right", "left"]),
    vol.Optional(ATTR_DENSITY, default=DEFAULT_DENSITY): _PERCENT,
    vol.Optional(ATTR_SPEED, default=DEFAULT_SPEED): _PERCENT,
    vol.Optional(ATTR_BRIGHTNESS): vol.All(vol.Coerce(int), vol.Range(min=1, max=255)),
}


def _seconds(value: Any) -> int:
    """Seconds from a number or an "HH:MM:SS" / "MM:SS" string."""
    if isinstance(value, bool):
        raise vol.Invalid("duration must be seconds or HH:MM:SS")
    if isinstance(value, (int, float)):
        return int(value)
    try:
        parts = [int(part) for part in str(value).strip().split(":")]
    except ValueError as err:
        raise vol.Invalid("duration must be seconds or HH:MM:SS") from err
    if not 1 <= len(parts) <= 3 or any(part < 0 for part in parts):
        raise vol.Invalid("duration must be seconds or HH:MM:SS")
    total = 0
    for part in parts:
        total = total * 60 + part
    return total


_STEP = vol.Schema(
    {
        vol.Required(ATTR_EFFECT): cv.string,
        vol.Required(ATTR_DURATION): vol.All(_seconds, vol.Range(min=1, max=0xFFFF)),
    }
)
PLAY_PLAYLIST_SCHEMA = {
    vol.Required(ATTR_STEPS): vol.All(
        cv.ensure_list, vol.Length(min=1, max=IOTBT_PLAYLIST_MAX_STEPS), [_STEP]
    ),
    vol.Optional(ATTR_BRIGHTNESS): vol.All(vol.Coerce(int), vol.Range(min=1, max=255)),
}
DELETE_EFFECT_SCHEMA = {vol.Required(ATTR_NAME): cv.string}
PLAY_EFFECT_SCHEMA = {
    vol.Required(ATTR_NAME): cv.string,
    vol.Optional(ATTR_FORCE_UPLOAD, default=False): cv.boolean,
}

_SERVICES: tuple[tuple[str, dict[Any, Any], str], ...] = (
    (SERVICE_SET_SEGMENTS, SET_SEGMENTS_SCHEMA, "async_set_segments"),
    (SERVICE_SET_ANIMATION, SET_ANIMATION_SCHEMA, "async_set_animation"),
    (SERVICE_UPLOAD_ANIMATION, UPLOAD_ANIMATION_SCHEMA, "async_upload_animation"),
    (SERVICE_PLAY_ANIMATION, PLAY_ANIMATION_SCHEMA, "async_play_animation"),
    (SERVICE_SAVE_EFFECT, SAVE_EFFECT_SCHEMA, "async_save_effect"),
    (SERVICE_DELETE_EFFECT, DELETE_EFFECT_SCHEMA, "async_delete_effect"),
    (SERVICE_SET_PIXELS, SET_PIXELS_SCHEMA, "async_set_pixels"),
    (SERVICE_PLAY_PLAYLIST, PLAY_PLAYLIST_SCHEMA, "async_play_playlist"),
    (SERVICE_PLAY_EFFECT, PLAY_EFFECT_SCHEMA, "async_play_effect"),
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the light actions once, when the integration loads."""
    for name, schema, method in _SERVICES:
        service.async_register_platform_entity_service(
            hass, DOMAIN, name, entity_domain=LIGHT_DOMAIN, schema=schema, func=method
        )


# Every command goes over the light's one Bluetooth link.
PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SurplifeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the whole-lamp entity, plus segment entities once supported."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities([SurplifeLight(coordinator, entry)])
    added_segments = False

    @callback
    def _async_add_segments() -> None:
        nonlocal added_segments
        if added_segments or not _supports_segments(coordinator):
            return
        added_segments = True
        async_add_entities(
            SurplifeSegmentLight(coordinator, index) for index in range(coordinator.segment_count)
        )

    # Segment support is only known after the first poll identifies the lamp.
    entry.async_on_unload(coordinator.async_add_listener(_async_add_segments))
    _async_add_segments()


def _is_star(coordinator: SurplifeCoordinator) -> bool:
    resolution = coordinator.client.resolution if coordinator.client is not None else None
    return (
        resolution is not None
        and resolution.codec == "iotbt-ea81"
        and resolution.product_id == STAR_PRODUCT_ID
    )


def _supports_segments(coordinator: SurplifeCoordinator) -> bool:
    client = coordinator.client
    resolution = client.resolution if client is not None else None
    return resolution is not None and "segments" in resolution.capabilities


class SurplifeLight(SurplifeEntity, LightEntity):
    """Whole-lamp RGB/single-white controls only."""

    _attr_name = None
    _attr_supported_color_modes = {ColorMode.RGB, ColorMode.WHITE}

    def __init__(self, coordinator: SurplifeCoordinator, entry: SurplifeConfigEntry) -> None:
        super().__init__(coordinator)
        if coordinator.is_matrix:
            self._attr_supported_color_modes = {ColorMode.BRIGHTNESS}
            self._attr_color_mode = ColorMode.BRIGHTNESS
            self._attr_supported_features = LightEntityFeature(0)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.address)},
            connections={(dr.CONNECTION_BLUETOOTH, coordinator.address)},
            manufacturer="MIHEAL / Surplife",
            name=entry.title,
        )
        self._async_update_attrs()

    @property
    def available(self) -> bool:
        """Follow the coordinator, which knows the connection mode."""
        return self.coordinator.device_available

    @callback
    def _async_update_attrs(self) -> None:
        # None until the first refresh, whatever the coordinator's type says.
        state: LightState | None = self.coordinator.data
        if state is None:
            return
        self._attr_is_on = state.power
        self._attr_brightness = state.brightness
        # The lamp keeps its color with the brightness built in. Home Assistant wants
        # the color at full strength, with brightness kept separately.
        rgb = state.rgb
        if rgb is not None and max(rgb) > 0:
            peak = max(rgb)
            rgb = cast(tuple[int, int, int], tuple(round(part * 255 / peak) for part in rgb))
        self._attr_rgb_color = rgb
        # White mode is indicated by white > 0 (the IOTBT codec sets white=0
        # in color mode). RGB may be non-zero in white mode since HSV is still
        # computed, so we rely on the white field as the authoritative signal.
        is_white = bool(state.white and state.white > 0)
        self._attr_color_mode = ColorMode.WHITE if is_white else ColorMode.RGB
        self._attr_assumed_state = state.assumed
        client = self.coordinator.client
        if self.coordinator.is_matrix:
            self._attr_supported_color_modes = {ColorMode.BRIGHTNESS}
            self._attr_color_mode = ColorMode.BRIGHTNESS
            self._attr_supported_features = LightEntityFeature(0)
            self._attr_effect_list = None
            self._attr_effect = None
        elif self.coordinator.is_curtain:
            # The curtain is RGB-only, with built-in effects and an uploaded animation.
            self._attr_supported_color_modes = {ColorMode.RGB}
            self._attr_color_mode = ColorMode.RGB
            self._attr_supported_features = LightEntityFeature.EFFECT
            self._attr_effect_list = [*curtain_c2.effect_list(), *self._saved_names()]
            effect = curtain_c2.effect_name_for_state(state.mode, state.effect)
            library = self.coordinator.library
            flash_entry = library.flash_entry if library is not None else None
            if effect == curtain_c2.EFFECT_ANIMATION and flash_entry is not None:
                effect = flash_entry.name
            self._attr_effect = effect
        elif _is_star(self.coordinator):
            # IOTBT star: the app's built-in shows. Byte 7 is 0x25 while one plays.
            self._attr_supported_features = LightEntityFeature.EFFECT
            self._attr_effect_list = [EFFECT_OFF, *SHOW_NAMES]
            if state.animation_model is None:
                self._attr_effect = EFFECT_OFF
            else:
                # A show started from the app or remote has no name we can know.
                self._attr_effect = getattr(client, "star_show", None)
        elif _supports_segments(self.coordinator):
            self._attr_supported_features = LightEntityFeature.EFFECT
            self._attr_effect_list = [
                EFFECT_OFF,
                *PRESET_NAMES,
                *ANIMATION_NAMES,
                *MOOD_NAMES,
                *self._saved_names(),
            ]
            animation_name = self.coordinator.animation_name()
            segments = client.segments if client else None
            pixels = self.coordinator.pixels
            if is_white:
                effect = EFFECT_OFF
            elif animation_name is not None:
                effect = animation_name
            elif pixels is not None and pixels.name is not None:
                effect = pixels.name
            elif state.segment_mode in ("pixels", "playlist", "unknown"):
                # Something plays, but not an effect from the list (an unsaved
                # drawing, a playlist or a mode set in the app): don't claim "off".
                effect = None
            elif state.segment_mode == "remote_color":
                # The remote replaced whatever HA last painted.
                effect = EFFECT_OFF
            else:
                effect = (
                    matching_preset(segments)
                    or self._matching_saved_segments(segments)
                    or EFFECT_OFF
                )
            self._attr_effect = effect
        else:
            self._attr_supported_features = LightEntityFeature(0)
            self._attr_effect_list = None
            self._attr_effect = None
        advert = self.coordinator.advert_info
        product_id = (
            state.product_id
            if state.product_id is not None
            else (advert.product_id if advert is not None else None)
        )
        product = product_for(product_id) if product_id is not None else None
        attributes: dict[str, Any] = {}
        if product is not None:
            attributes["product_id"] = product.product_id
            attributes["support_tier"] = product.tier
        resolution = client.resolution if client is not None else None
        if resolution is not None and "experimental" in resolution.capabilities:
            attributes["experimental"] = True
        if client is not None and client.strip_profile is not None:
            profile = client.strip_profile
            attributes["segment_count"] = profile.segment_count
            attributes["led_count"] = profile.point_count
            attributes["ic_type"] = profile.ic_type
            attributes["color_order"] = profile.color_order
        segments = client.segments if client is not None else None
        if segments is not None and not is_white:
            attributes["segment_colors"] = [list(rgb) for rgb in segments]
        self._attr_extra_state_attributes = attributes
        if product is not None:
            model = product.label
        elif self.coordinator.is_matrix:
            width, height = self.coordinator.matrix_grid_size
            model = f"Surplife LED matrix {width}x{height}"
        elif self.coordinator.is_curtain and product_id is not None:
            model = f"Curtain lights (IOTBT, product {product_id:#04x})"
        elif state.model_num is not None:
            model = f"DX23012 ({state.model_num:#04x})"
        else:
            model = "DX23012"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.address)},
            connections={(dr.CONNECTION_BLUETOOTH, self.coordinator.address)},
            manufacturer="MIHEAL / Surplife",
            model=model,
            name=self.coordinator.config_entry.title,
            sw_version=(
                str(state.firmware_version)
                if state.firmware_version is not None
                else advert.version_label
                if advert is not None
                else None
            ),
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        requested_brightness = cast(int | None, kwargs.get(ATTR_BRIGHTNESS))
        brightness = (
            requested_brightness
            if requested_brightness is not None
            else self.brightness
            if self.brightness is not None
            else 255
        )
        if self.coordinator.is_matrix:
            if requested_brightness is not None:
                if self.coordinator.data is not None and self.coordinator.data.power is False:
                    await self.coordinator.async_set_power(True)
                await self.coordinator.async_set_brightness(requested_brightness)
            else:
                await self.coordinator.async_set_power(True)
            return
        if self.coordinator.is_curtain:
            await self._async_turn_on_curtain(requested_brightness, brightness, kwargs)
            return
        effect = cast(str | None, kwargs.get(ATTR_EFFECT))
        if effect is not None and effect != EFFECT_OFF and _is_star(self.coordinator):
            # The star only plays its own shows; other lights' effects don't reach it.
            if effect not in SHOW_NAMES:
                raise invalid("unknown_effect", f"unknown effect {effect}", effect=effect)
            percent = (
                None
                if requested_brightness is None
                else max(1, round(requested_brightness / 255 * 100))
            )
            await self.coordinator.async_play_star_show(effect, percent)
            return
        if effect is not None and effect != EFFECT_OFF:
            if (saved := self._saved_entry(effect)) is not None:
                await self._async_play_entry(saved, requested_brightness)
            elif effect in PRESET_NAMES:
                await self.coordinator.async_set_preset(effect, requested_brightness)
            elif effect in ANIMATION_NAMES:
                await self._async_animate(effect, brightness=requested_brightness)
            elif effect in MOOD_NAMES:
                try:
                    await self.coordinator.async_set_mood(effect, requested_brightness)
                except (RuntimeError, ValueError) as err:
                    raise command_error(err) from err
            else:
                raise invalid("unknown_effect", f"unknown effect {effect}", effect=effect)
        elif effect == EFFECT_OFF and ATTR_RGB_COLOR not in kwargs:
            rgb = self.rgb_color or (255, 255, 255)
            await self.coordinator.async_set_rgb(rgb, brightness)
        elif ATTR_RGB_COLOR in kwargs:
            await self.coordinator.async_set_rgb(kwargs[ATTR_RGB_COLOR], brightness)
        elif ATTR_WHITE in kwargs:
            requested_white = cast(int | None, kwargs[ATTR_WHITE])
            await self.coordinator.async_set_white(
                requested_white if requested_white is not None else 255
            )
        elif ATTR_BRIGHTNESS in kwargs:
            try:
                await self.coordinator.async_set_brightness(brightness)
            except ValueError as err:
                raise command_error(err) from err
        else:
            await self.coordinator.async_set_power(True)

    async def _async_turn_on_curtain(
        self, requested: int | None, brightness: int, kwargs: dict[str, Any]
    ) -> None:
        percent = None if requested is None else max(1, round(requested / 255 * 100))
        if (effect := kwargs.get(ATTR_EFFECT)) is not None:
            if (saved := self._saved_entry(effect)) is not None:
                await self._async_play_entry(saved, requested)
            elif effect == curtain_c2.EFFECT_ANIMATION:
                await self.coordinator.async_play_animation(brightness_percent=percent)
            else:
                try:
                    effect_id = curtain_c2.effect_id_from_name(effect)
                except ValueError as err:
                    raise command_error(err) from err
                await self.coordinator.async_set_effect(effect_id, percent)
        elif ATTR_RGB_COLOR in kwargs:
            await self.coordinator.async_set_rgb(kwargs[ATTR_RGB_COLOR], brightness)
        elif ATTR_WHITE in kwargs:
            # The curtain has no white channel: white is an RGB color.
            await self.coordinator.async_set_rgb((255, 255, 255), kwargs[ATTR_WHITE] or 255)
        elif requested is not None:
            await self.coordinator.async_set_brightness(requested)
        else:
            await self.coordinator.async_set_power(True)

    async def async_upload_animation(self, **kwargs: Any) -> None:
        """Upload an image or GIF to the curtain's flash and play it (entity service)."""
        source = await animation.async_read_source(
            self.hass, path=kwargs.get(ATTR_PATH), url=kwargs.get(ATTR_URL)
        )
        await animation.async_upload(
            self.hass,
            self.coordinator,
            source,
            mode=kwargs[ATTR_MODE],
            speed=kwargs[ATTR_SPEED],
            brightness=kwargs[ATTR_BRIGHTNESS],
            controller_side=kwargs.get(ATTR_CONTROLLER_SIDE),
            flip=kwargs.get(ATTR_FLIP),
            max_frames=kwargs.get(ATTR_MAX_FRAMES),
            resample=kwargs[ATTR_RESAMPLE],
            force_upload=kwargs[ATTR_FORCE_UPLOAD],
        )

    async def async_play_animation(self, **kwargs: Any) -> None:
        """Play the animation stored in the curtain's flash (entity service)."""
        if not self.coordinator.is_curtain:
            raise invalid(
                "not_a_curtain", "this device is not a curtain light, or it is not connected yet"
            )
        try:
            await self.coordinator.async_play_animation(
                kwargs[ATTR_MODE], kwargs[ATTR_SPEED], kwargs[ATTR_BRIGHTNESS]
            )
        except (RuntimeError, ValueError, OSError, TimeoutError) as err:
            raise command_error(err) from err

    async def async_set_segments(
        self, colors: list[tuple[int, int, int]], brightness: int | None = None
    ) -> None:
        """Give each lamp segment its own color (entity service)."""
        client = self.coordinator.client
        resolution = client.resolution if client is not None else None
        if resolution is not None and "segments" not in resolution.capabilities:
            raise invalid("no_segments", "this light does not support per-segment color")
        try:
            await self.coordinator.async_set_segments(list(colors), brightness)
        except (RuntimeError, ValueError) as err:
            raise command_error(err) from err

    async def async_set_animation(
        self,
        effect: str,
        speed: int | None = None,
        density: int | None = None,
        direction: str | None = None,
        colors: list[tuple[int, int, int]] | None = None,
        background_color: tuple[int, int, int] | None = None,
        brightness: int | None = None,
    ) -> None:
        """Start a built-in animation with custom options (entity service)."""
        if not _supports_segments(self.coordinator):
            raise invalid("no_animations", "this light does not support animations")
        await self._async_animate(
            effect,
            brightness=brightness,
            speed=speed,
            density=density,
            direction=direction,
            colors=list(colors) if colors else None,
            background=background_color,
        )

    async def async_set_pixels(
        self,
        colors: list[tuple[int, int, int]],
        mode: str,
        direction: str,
        density: int,
        speed: int,
        brightness: int | None = None,
    ) -> None:
        """Draw one color per LED point and animate it (entity service)."""
        if not _supports_segments(self.coordinator):
            raise invalid("no_pixels", "this light does not support pixel drawings")
        command = PixelCommand(
            colors=tuple(colors),
            mode=PIXEL_MODES[mode],
            direction=DIRECTIONS[direction],
            density=density,
            speed=speed,
            brightness=100 if brightness is None else max(1, round(brightness / 255 * 100)),
        )
        try:
            await self.coordinator.async_set_pixels(command)
        except (RuntimeError, ValueError) as err:
            raise command_error(err) from err

    async def async_play_playlist(
        self, steps: list[dict[str, Any]], brightness: int | None = None
    ) -> None:
        """Have the lamp cycle through scenes and animations by itself (entity service)."""
        if not _supports_segments(self.coordinator):
            raise invalid("no_playlists", "this light does not support playlists")
        if brightness is None:
            state = self.coordinator.data
            brightness = state.brightness if state is not None and state.brightness else 255
        percent = max(1, round(brightness / 255 * 100))
        try:
            commands = [
                (self._playlist_command(step[ATTR_EFFECT], percent), step[ATTR_DURATION])
                for step in steps
            ]
            await self.coordinator.async_play_playlist(commands)
        except (LibraryError, RuntimeError, ValueError) as err:
            raise command_error(err) from err

    def _playlist_command(self, effect: str, percent: int) -> AnimationCommand:
        """The animation command for a playlist step: a scene, animation or saved one."""
        saved = self._saved_entry(effect)
        if saved is not None and saved.kind == KIND_ANIMATION:
            command = animation_from_params(saved.params, name=saved.name)
        elif effect in MOOD_NAMES:
            command = mood_named(effect).command(percent)
        elif effect in ANIMATION_NAMES:
            command = self.coordinator.animation_command(effect)
        else:
            raise invalid(
                "not_a_playlist_step",
                f"{effect!r} cannot be a playlist step: use a scene, a built-in animation "
                "or a saved animation",
                effect=effect,
            )
        return replace(command, brightness=percent)

    # -- saved effects -------------------------------------------------------

    def _library_kinds(self) -> tuple[str, ...]:
        """The kinds of saved effect this light can play."""
        if self.coordinator.is_curtain:
            return (KIND_FRAMES,)
        if _supports_segments(self.coordinator):
            return (KIND_ANIMATION, KIND_SEGMENTS, KIND_PIXELS)
        return ()

    def _saved_names(self) -> list[str]:
        library = self.coordinator.library
        return library.names(self._library_kinds()) if library is not None else []

    def _saved_entry(self, name: str) -> LibraryEntry | None:
        library = self.coordinator.library
        entry = library.get(name) if library is not None else None
        return entry if entry is not None and entry.kind in self._library_kinds() else None

    def _matching_saved_segments(self, segments: Sequence[Any] | None) -> str | None:
        library = self.coordinator.library
        if library is None or not segments:
            return None
        current = [tuple(rgb) for rgb in segments]
        for entry in library.entries:
            if entry.kind == KIND_SEGMENTS and segments_from_params(entry.params) == current:
                return entry.name
        return None

    def _builtin_effect_names(self) -> list[str]:
        """Names a saved effect may not take (on any kind of light)."""
        return [
            EFFECT_OFF,
            *PRESET_NAMES,
            *ANIMATION_NAMES,
            *MOOD_NAMES,
            *curtain_c2.effect_list(),
        ]

    def _require_library(self) -> Any:
        library = self.coordinator.library
        if library is None or not self._library_kinds():
            raise invalid(
                "no_library",
                "saved effects need a symphony segment lamp or a curtain light that is "
                "connected and identified",
            )
        return library

    async def _async_play_entry(
        self, entry: LibraryEntry, brightness: int | None, *, force_upload: bool = False
    ) -> None:
        """Replay a saved effect; ``brightness`` (0-255) overrides the saved one."""
        percent = None if brightness is None else max(1, round(brightness / 255 * 100))
        try:
            if entry.kind == KIND_ANIMATION:
                command = animation_from_params(entry.params, name=entry.name)
                if percent is not None:
                    command = replace(command, brightness=percent)
                await self.coordinator.async_send_animation(command)
            elif entry.kind == KIND_SEGMENTS:
                await self.coordinator.async_set_segments(
                    segments_from_params(entry.params), brightness
                )
            elif entry.kind == KIND_PIXELS:
                pixels = pixels_from_params(entry.params, name=entry.name)
                if percent is not None:
                    pixels = replace(pixels, brightness=percent)
                await self.coordinator.async_set_pixels(pixels)
            else:
                await animation.async_play_saved(
                    self.hass,
                    self.coordinator,
                    self._require_library(),
                    entry,
                    force_upload=force_upload,
                    brightness=percent,
                )
        except (LibraryError, RuntimeError, ValueError) as err:
            raise command_error(err) from err

    async def async_save_effect(self, **kwargs: Any) -> None:
        """Save what this light shows now (or a curtain picture) as a named effect."""
        library = self._require_library()
        name = kwargs[ATTR_NAME]
        reserved = self._builtin_effect_names()
        frame_fields = {key: kwargs[key] for key in _FRAME_FIELDS if key in kwargs}
        try:
            if self.coordinator.is_curtain:
                await self._async_save_picture(library, name, reserved, kwargs, frame_fields)
            else:
                if ATTR_SOURCE in kwargs or frame_fields:
                    raise invalid(
                        "curtain_only_options",
                        "source and the upload options are only for curtain lights",
                    )
                command = self.coordinator.animation
                pixels = self.coordinator.pixels
                colors = self.coordinator.segment_colors()
                if command is not None:
                    kind, params = KIND_ANIMATION, animation_params(command)
                elif pixels is not None:
                    kind, params = KIND_PIXELS, pixels_params(pixels)
                elif colors is not None:
                    kind, params = KIND_SEGMENTS, segments_params(colors)
                else:
                    raise invalid(
                        "nothing_to_save",
                        "nothing to save: start an animation, preset or colors from Home "
                        "Assistant first (the lamp cannot report effects set in the app)",
                    )
                await library.async_add(name, kind, params, reserved=reserved)
        except LibraryError as err:
            raise command_error(err) from err
        self.coordinator.async_update_listeners()

    async def _async_save_picture(
        self,
        library: Any,
        name: str,
        reserved: list[str],
        kwargs: dict[str, Any],
        frame_fields: dict[str, Any],
    ) -> None:
        if source_id := kwargs.get(ATTR_SOURCE):
            source = await animation.async_resolve_media(self.hass, source_id, self.entity_id)
            options = FrameOptions.from_dict(frame_fields)
        elif self.coordinator.last_upload is not None:
            data, source_name, last = self.coordinator.last_upload
            source = animation.AnimationSource(data, source_name)
            options = FrameOptions.from_dict({**last.to_dict(), **frame_fields})
        else:
            raise invalid(
                "no_picture_to_save",
                "nothing to save: give a source picture, or upload one with upload_animation first",
            )
        # Fail now, not when the effect is played, if the picture cannot be used.
        width, height = self.coordinator.curtain_grid_size
        await animation.async_check_source(self.hass, source, options, width=width, height=height)
        await library.async_add(
            name,
            KIND_FRAMES,
            options.to_dict(),
            reserved=reserved,
            source=source.data,
            source_name=source.name,
        )

    async def async_delete_effect(self, **kwargs: Any) -> None:
        """Delete a saved effect (and its picture)."""
        library = self._require_library()
        if self._saved_entry(kwargs[ATTR_NAME]) is None:
            raise invalid(
                "no_saved_effect",
                f"this light has no saved effect called {kwargs[ATTR_NAME]!r}",
                name=kwargs[ATTR_NAME],
            )
        try:
            await library.async_delete(kwargs[ATTR_NAME])
        except LibraryError as err:
            raise command_error(err) from err
        self.coordinator.async_update_listeners()

    async def async_play_effect(self, **kwargs: Any) -> None:
        """Play a saved effect; ``force_upload`` rewrites a curtain's flash anyway."""
        entry = self._saved_entry(kwargs[ATTR_NAME])
        if entry is None:
            raise invalid(
                "no_saved_effect",
                f"this light has no saved effect called {kwargs[ATTR_NAME]!r}",
                name=kwargs[ATTR_NAME],
            )
        await self._async_play_entry(entry, None, force_upload=kwargs[ATTR_FORCE_UPLOAD])

    async def _async_animate(self, effect: str, **options: Any) -> None:
        try:
            await self.coordinator.async_set_animation(effect, **options)
        except (RuntimeError, ValueError) as err:
            raise command_error(err) from err

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_power(False)

    @callback
    def _handle_coordinator_update(self) -> None:
        self._async_update_attrs()
        self.async_write_ha_state()


class SurplifeSegmentLight(SurplifeEntity, LightEntity):
    """One addressable segment of a symphony lamp (segment 1 is the top).

    The lamp has a single brightness, so a segment's brightness is applied by
    scaling its color.
    """

    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_color_mode = ColorMode.RGB
    _attr_translation_key = "segment"
    # 20+ per lamp. Effects, scenes and actions address segments through the main
    # light, so these are opt-in (only new registrations; existing ones are kept).
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: SurplifeCoordinator, index: int) -> None:
        super().__init__(coordinator, f"-segment-{index + 1}")
        self._index = index
        self._attr_translation_placeholders = {"number": str(index + 1)}
        self._async_update_attrs()

    @property
    def available(self) -> bool:
        """Follow the coordinator, which knows the connection mode."""
        return self.coordinator.device_available

    @callback
    def _async_update_attrs(self) -> None:
        colors = self.coordinator.segment_colors()
        rgb = colors[self._index] if colors is not None and self._index < len(colors) else None
        state = self.coordinator.data
        self._attr_assumed_state = bool(state and state.assumed)
        if rgb is None or max(rgb) == 0:
            self._attr_is_on = False if state is not None else None
            return
        peak = max(rgb)
        self._attr_is_on = True
        self._attr_rgb_color = tuple(round(part * 255 / peak) for part in rgb)  # type: ignore[assignment]
        self._attr_brightness = peak

    async def async_turn_on(self, **kwargs: Any) -> None:
        rgb = cast(
            tuple[int, int, int],
            kwargs.get(ATTR_RGB_COLOR) or self.rgb_color or (255, 255, 255),
        )
        brightness = cast(int | None, kwargs.get(ATTR_BRIGHTNESS))
        if brightness is None:
            brightness = self.brightness if self.is_on and self.brightness else 255
        scaled = tuple(round(part * brightness / 255) for part in rgb)
        if max(scaled) == 0:
            scaled = (1, 1, 1)
        await self._async_set(scaled)  # type: ignore[arg-type]

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set((0, 0, 0))

    async def _async_set(self, rgb: tuple[int, int, int]) -> None:
        try:
            await self.coordinator.async_set_segment_color(self._index, rgb)
        except (RuntimeError, ValueError) as err:
            raise command_error(err) from err

    @callback
    def _handle_coordinator_update(self) -> None:
        self._async_update_attrs()
        self.async_write_ha_state()
