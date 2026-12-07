"""Error branches of the curtain picture helpers in animation.py."""

from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from PIL import Image

from custom_components.surplife_ble import animation
from custom_components.surplife_ble.animation import AnimationError
from custom_components.surplife_ble.core.library import LibraryError


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), (255, 0, 0)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_decode_rejects_an_out_of_range_frame_limit() -> None:
    with pytest.raises(AnimationError):
        animation.decode_animation(_png(), max_frames=0)
    with pytest.raises(AnimationError, match="between 1 and 56"):
        animation.decode_animation(_png(), max_frames=57, width=30, height=30)


def test_reading_a_directory_is_an_animation_error(tmp_path: Path) -> None:
    with pytest.raises(AnimationError, match="cannot read"):
        animation._read_file(str(tmp_path))


def test_media_type_checks() -> None:
    assert animation.is_supported_media_type(None) is False
    assert animation.is_supported_media_type("IMAGE/gif") is True
    assert animation.is_supported_media_type("video/mp4") is False


async def test_a_network_error_becomes_an_animation_error(hass: HomeAssistant) -> None:
    session = MagicMock()
    session.get.side_effect = OSError("unreachable")
    with (
        patch.object(animation, "async_get_clientsession", return_value=session),
        pytest.raises(AnimationError, match="could not download"),
    ):
        await animation.async_read_source(hass, url="http://example.invalid/a.gif")


async def test_an_unresolvable_media_source_is_an_animation_error(hass: HomeAssistant) -> None:
    with (
        patch.object(animation.media_source, "async_resolve_media", side_effect=ValueError("nope")),
        pytest.raises(AnimationError, match="cannot resolve media"),
    ):
        await animation.async_resolve_media(hass, "media-source://media_source/local/a.gif")


def _coordinator(*, curtain: bool = True) -> MagicMock:
    coordinator = MagicMock()
    coordinator.is_curtain = curtain
    coordinator.controller_side = "left"
    coordinator.flip = False
    coordinator.upload_digest.return_value = "digest"
    coordinator.async_play_animation = AsyncMock(side_effect=RuntimeError("link lost"))
    return coordinator


def _library(*, error: Exception | None = None) -> MagicMock:
    library = MagicMock()
    library.flash_digest = "digest"
    library.async_read_source = AsyncMock(side_effect=error, return_value=_png())
    library.async_set_flash = AsyncMock()
    return library


ENTRY = SimpleNamespace(id="abc", name="Saved", params={})


async def test_play_saved_needs_a_curtain(hass: HomeAssistant) -> None:
    with pytest.raises(AnimationError, match="not a curtain"):
        await animation.async_play_saved(hass, _coordinator(curtain=False), _library(), ENTRY)


async def test_play_saved_reports_a_missing_library_file(hass: HomeAssistant) -> None:
    with pytest.raises(AnimationError, match="gone"):
        await animation.async_play_saved(
            hass, _coordinator(), _library(error=LibraryError("gone")), ENTRY
        )


async def test_play_saved_turns_device_errors_into_command_errors(hass: HomeAssistant) -> None:
    coordinator = _coordinator()
    with pytest.raises(HomeAssistantError):
        await animation.async_play_saved(hass, coordinator, _library(), ENTRY, brightness=40)
    coordinator.async_play_animation.assert_awaited_once()
    assert coordinator.async_play_animation.await_args.args[2] == 40
