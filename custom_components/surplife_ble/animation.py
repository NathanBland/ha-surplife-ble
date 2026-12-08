"""Shared pipeline that turns an image or GIF into an uploaded curtain animation.

Used by the ``surplife_ble.upload_animation`` service and the Screen media player. Every
upload writes the device flash, so avoid calling it at a high rate.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from aiohttp import ClientTimeout
from homeassistant.components import media_source
from homeassistant.components.media_player import async_process_play_media_url
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import get_url

from .const import DOMAIN
from .core import curtain_c2
from .core.library import FrameOptions, LibraryEntry, LibraryError, upload_digest
from .errors import command_error

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import SurplifeCoordinator
    from .library import EffectLibrary

MAX_SOURCE_BYTES = 5 * 1024 * 1024
_DOWNLOAD_CHUNK = 64 * 1024
# media_type values accepted by the Screen media player besides image/*.
_PLAIN_MEDIA_TYPES = {"url", "image", "animation"}


class AnimationError(ServiceValidationError):
    """A picture, file or URL that can't be used."""

    def __init__(self, message: str) -> None:
        super().__init__(
            message,
            translation_domain=DOMAIN,
            translation_key="invalid_media",
            translation_placeholders={"error": message},
        )


@dataclass(frozen=True, slots=True)
class AnimationSource:
    """The raw bytes of an image file and a short name for it."""

    data: bytes
    name: str


@dataclass(frozen=True, slots=True)
class DecodedAnimation:
    """Buffer-order frames ready to upload, and a PNG preview of the first frame."""

    frames: list[list[curtain_c2.RGB]]
    preview_png: bytes


def decode_animation(
    data: bytes,
    *,
    resample: str = "box",
    max_frames: int | None = None,
    controller_side: str = "left",
    flip: bool = False,
    width: int = curtain_c2.GRID,
    height: int = curtain_c2.GRID,
) -> DecodedAnimation:
    """Decode image bytes into curtain frames and a preview. Blocking: run in an executor.

    Raises :class:`AnimationError` for unreadable images and for more than ``max_frames``
    frames (capped at the device's 102,400-byte flash limit for ``width x height``).
    """
    grid_limit = curtain_c2.max_upload_frames(width, height)
    if max_frames is None:
        limit = grid_limit
    elif not 1 <= max_frames <= grid_limit:
        raise AnimationError(
            f"max_frames must be between 1 and {grid_limit} for a {width}x{height} curtain "
            f"({curtain_c2.MAX_UPLOAD_BYTES} bytes)"
        )
    else:
        limit = max_frames
    try:
        loaded = curtain_c2.load_image_frames(
            io.BytesIO(data),
            resample=resample,
            max_frames=limit,
            controller_side=controller_side,
            flip=flip,
            count_all=False,
            width=width,
            height=height,
        )
        if loaded.total > limit:
            raise AnimationError(
                f"too many frames: the animation has more than {limit} frames "
                f"(a {width}x{height} curtain holds at most {grid_limit} frames, "
                f"{curtain_c2.MAX_UPLOAD_BYTES} bytes). "
                "Use fewer frames or a lower frame rate."
            )
        preview = curtain_c2.render_preview_png(
            curtain_c2.frame_to_image(
                loaded.frames[0],
                controller_side=controller_side,
                flip=flip,
                width=width,
                height=height,
            ),
            width=width,
            height=height,
        )
    except AnimationError:
        raise
    except (ValueError, RuntimeError) as err:
        raise AnimationError(str(err)) from err
    return DecodedAnimation(loaded.frames, preview)


def _read_file(path: str) -> bytes:
    file = Path(path)
    try:
        size = file.stat().st_size
        if size > MAX_SOURCE_BYTES:
            raise AnimationError(
                f"{file.name} is too large ({size} bytes, the limit is {MAX_SOURCE_BYTES})"
            )
        return file.read_bytes()
    except FileNotFoundError as err:
        raise AnimationError(f"file not found: {path}") from err
    except OSError as err:
        raise AnimationError(f"cannot read {path}: {err}") from err


async def _async_read_path(
    hass: HomeAssistant, path: str, *, check_allowed: bool = True
) -> AnimationSource:
    if check_allowed and not hass.config.is_allowed_path(path):
        raise AnimationError(
            f"{path} is not in an allowed directory. Add it to allowlist_external_dirs "
            "or use a media source."
        )
    data = await hass.async_add_executor_job(_read_file, path)
    return AnimationSource(data, Path(path).name)


_DOWNLOAD_TIMEOUT = ClientTimeout(total=30)


async def _async_read_url(hass: HomeAssistant, url: str) -> AnimationSource:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise AnimationError("url must start with http:// or https://")
    session = async_get_clientsession(hass)
    try:
        async with session.get(url, timeout=_DOWNLOAD_TIMEOUT) as response:
            if response.status != 200:
                raise AnimationError(f"download failed with HTTP status {response.status}")
            length = response.headers.get("Content-Length")
            if length and length.isdigit() and int(length) > MAX_SOURCE_BYTES:
                raise AnimationError(
                    f"the download is too large ({length} bytes, the limit is "
                    f"{MAX_SOURCE_BYTES})"
                )
            data = bytearray()
            async for chunk in response.content.iter_chunked(_DOWNLOAD_CHUNK):
                data.extend(chunk)
                if len(data) > MAX_SOURCE_BYTES:
                    raise AnimationError(
                        f"the download is too large (the limit is {MAX_SOURCE_BYTES} bytes)"
                    )
    except AnimationError:
        raise
    except Exception as err:  # network errors from aiohttp or the OS
        raise AnimationError(f"could not download {url}: {err}") from err
    name = Path(parsed.path).name or parsed.netloc
    return AnimationSource(bytes(data), name)


async def async_read_source(
    hass: HomeAssistant, *, path: str | None = None, url: str | None = None
) -> AnimationSource:
    """Read an image from an allowed local path or download it from a URL (5 MB cap)."""
    if bool(path) == bool(url):
        raise AnimationError("provide exactly one of path or url")
    if path:
        return await _async_read_path(hass, path)
    assert url is not None
    return await _async_read_url(hass, url)


def is_supported_media_type(media_type: str | None) -> bool:
    """True for image/* and the plain types url, image and animation."""
    if not media_type:
        return False
    media_type = media_type.lower()
    return media_type.startswith("image/") or media_type in _PLAIN_MEDIA_TYPES


async def async_resolve_media(
    hass: HomeAssistant, media_id: str, entity_id: str | None = None
) -> AnimationSource:
    """Resolve a media-source ID, http(s) URL or allowed local path to image bytes."""
    if media_source.is_media_source_id(media_id):
        try:
            play = await media_source.async_resolve_media(hass, media_id, entity_id)
        except Exception as err:  # media_source raises its own error types
            raise AnimationError(f"cannot resolve media {media_id}: {err}") from err
        name = Path(media_id.split("?")[0]).name or media_id
        local_path = getattr(play, "path", None)
        if local_path:
            source = await _async_read_path(hass, str(local_path), check_allowed=False)
            return AnimationSource(source.data, name)
        url = play.url
        if url.startswith("/"):
            url = async_process_play_media_url(hass, url)
            if url.startswith("/"):
                url = get_url(hass, allow_external=False) + url
        source = await _async_read_url(hass, url)
        return AnimationSource(source.data, name)
    if media_id.startswith(("http://", "https://")):
        return await _async_read_url(hass, media_id)
    return await _async_read_path(hass, media_id)


def _grid_size(coordinator: SurplifeCoordinator) -> tuple[int, int]:
    """Return the curtain matrix dimensions, falling back to 20x20 for partial mocks."""
    grid = getattr(coordinator, "curtain_grid_size", None)
    if (
        isinstance(grid, tuple)
        and len(grid) == 2
        and isinstance(grid[0], int)
        and isinstance(grid[1], int)
    ):
        return (grid[0], grid[1])
    return (curtain_c2.GRID, curtain_c2.GRID)


async def _async_prepare_upload(
    coordinator: SurplifeCoordinator,
    frames: list[list[curtain_c2.RGB]],
) -> tuple[list[curtain_c2.UploadStep] | None, str]:
    """Build upload steps off the event loop when supported and compute the digest."""
    if callable(getattr(type(coordinator), "async_build_upload", None)):
        steps = await coordinator.async_build_upload(frames)
        return steps, upload_digest(step.payload for step in steps)
    return None, coordinator.upload_digest(frames)


async def async_upload(
    hass: HomeAssistant,
    coordinator: SurplifeCoordinator,
    source: AnimationSource,
    *,
    mode: int = curtain_c2.DEFAULT_PLAY_MODE,
    speed: int = 50,
    brightness: int = 100,
    controller_side: str | None = None,
    flip: bool | None = None,
    max_frames: int | None = None,
    resample: str = "box",
    force_upload: bool = False,
) -> int:
    """Decode ``source``, upload it to the curtain's flash and play it. Returns the frame count.

    Skips writing flash when the exact same upload digest is already stored unless
    ``force_upload`` is True. ``controller_side`` and ``flip`` default to the orientation
    options of the config entry. A value given here overrides the option for this call.

    Raises :class:`AnimationError` with a clear message if the device is not a curtain,
    the animation has too many frames, or the device says it is too big.
    """
    if not coordinator.is_curtain:
        raise AnimationError(
            "this device is not a curtain light, or it is not connected yet"
        )
    width, height = _grid_size(coordinator)
    decoded = await hass.async_add_executor_job(
        partial(
            decode_animation,
            source.data,
            resample=resample,
            max_frames=max_frames,
            controller_side=controller_side or coordinator.controller_side,
            flip=coordinator.flip if flip is None else flip,
            width=width,
            height=height,
        )
    )
    try:
        library = getattr(coordinator, "library", None)
        steps, digest = await _async_prepare_upload(coordinator, decoded.frames)
        if force_upload or library is None or digest != library.flash_digest:
            await coordinator.async_upload_animation(
                decoded.frames,
                mode=mode,
                speed=speed,
                brightness_percent=brightness,
                title=source.name,
                preview_png=decoded.preview_png,
                steps=steps,
            )
        else:
            await coordinator.async_play_animation(mode, speed, brightness)
            coordinator.set_preview(source.name, decoded.preview_png)
            coordinator.async_update_listeners()
    except (curtain_c2.CurtainUploadError, RuntimeError, ValueError, OSError, TimeoutError) as err:
        raise command_error(err) from err
    # Kept so save_effect can store what is playing now.
    coordinator.last_upload = (
        source.data,
        source.name,
        FrameOptions(
            speed=speed,
            brightness=brightness,
            mode=mode,
            max_frames=max_frames,
            resample=resample,
            controller_side=controller_side,
            flip=flip,
        ),
    )
    return len(decoded.frames)


async def async_check_source(
    hass: HomeAssistant,
    source: AnimationSource,
    options: FrameOptions,
    *,
    width: int = curtain_c2.GRID,
    height: int = curtain_c2.GRID,
) -> int:
    """Decode a picture once to check it can be uploaded. Returns the frame count."""
    decoded = await hass.async_add_executor_job(
        partial(
            decode_animation,
            source.data,
            resample=options.resample,
            max_frames=options.max_frames,
            width=width,
            height=height,
        )
    )
    return len(decoded.frames)


async def async_play_saved(
    hass: HomeAssistant,
    coordinator: SurplifeCoordinator,
    library: EffectLibrary,
    entry: LibraryEntry,
    *,
    force_upload: bool = False,
    brightness: int | None = None,
) -> bool:
    """Play a saved picture on the curtain. Returns True if it had to be uploaded.

    The upload (about 30 s, and a flash write) is skipped when the same frames are
    already in flash, unless ``force_upload`` is set.
    """
    if not coordinator.is_curtain:
        raise AnimationError(
            "this device is not a curtain light, or it is not connected yet"
        )
    try:
        options = FrameOptions.from_dict(entry.params)
        if brightness is not None:
            options = replace(options, brightness=brightness)
        data = await library.async_read_source(entry)
    except LibraryError as err:
        raise AnimationError(str(err)) from err
    width, height = _grid_size(coordinator)
    grid_limit = curtain_c2.max_upload_frames(width, height)
    max_frames = (
        grid_limit if options.max_frames is None else min(options.max_frames, grid_limit)
    )
    decoded = await hass.async_add_executor_job(
        partial(
            decode_animation,
            data,
            resample=options.resample,
            max_frames=max_frames,
            controller_side=options.controller_side or coordinator.controller_side,
            flip=coordinator.flip if options.flip is None else options.flip,
            width=width,
            height=height,
        )
    )
    try:
        steps, digest = await _async_prepare_upload(coordinator, decoded.frames)
        upload = force_upload or digest != library.flash_digest
        if upload:
            await coordinator.async_upload_animation(
                decoded.frames,
                mode=options.mode,
                speed=options.speed,
                brightness_percent=options.brightness,
                title=entry.name,
                preview_png=decoded.preview_png,
                entry_id=entry.id,
                steps=steps,
            )
        else:
            await coordinator.async_play_animation(
                options.mode, options.speed, options.brightness
            )
            coordinator.set_preview(entry.name, decoded.preview_png)
            await library.async_set_flash(digest, entry.id)
    except (curtain_c2.CurtainUploadError, RuntimeError, ValueError, OSError, TimeoutError) as err:
        raise command_error(err) from err
    return upload
