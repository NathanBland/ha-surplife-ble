"""Pixel drawings (E1 04) and playlists (E1 02), checked against app captures."""

from __future__ import annotations

import pytest

from custom_components.surplife_ble.core.moods import mood_named
from custom_components.surplife_ble.core.pixels import PIXEL_MODES, stretch
from custom_components.surplife_ble.core.protocol import (
    iotbt_e1_animation,
    iotbt_e1_pixels,
    iotbt_e1_playlist,
)

OFF = (0, 0, 0)
RED, GREEN, BLUE = (255, 0, 0), (0, 255, 0), (0, 0, 255)
YELLOW, WHITE, MAGENTA = (255, 255, 0), (255, 255, 255), (255, 0, 255)

# The app's saved "My diy" drawing: flowing, left, density 80, speed 50.
MY_DIY = (
    "E1040001025032001D0000646464000064646400000000640000000064000000006400000000640000"
    "000064000000006400000000640000000064003C6464640000000064000000006400000000640000000064"
    "000000006400000000640000000064000000006400000000640078646464001E6464640000006464009664"
    "646400000000640000000064000000006400000000640000000064"
)
BLANK_EDITOR = "E1040100015064001D" + "0000000064" * 29

CHRISTMAS_1 = "E1010064030001645000A100000005A1006464A119E464A13BE464A166E464A1856464"
CUSTOM = "E1010064010001505000A100000006A1006464A11E6464A13C6464A15A6464A1786464A1966464"


def my_diy_points() -> list[tuple[int, int, int]]:
    points = [OFF] * 29
    points[0] = points[1] = RED
    points[10] = GREEN
    points[20:24] = [BLUE, YELLOW, WHITE, MAGENTA]
    return points


def test_pixel_frame_matches_the_saved_scribble() -> None:
    payload = iotbt_e1_pixels(
        my_diy_points(), mode=PIXEL_MODES["flowing"], direction=2, density=80, speed=50
    )
    assert payload.hex().upper() == MY_DIY


def test_blank_editor_frame() -> None:
    payload = iotbt_e1_pixels([OFF] * 29, density=80, speed=100, preview=True)
    assert payload.hex().upper() == BLANK_EDITOR


def test_pixel_brightness_scales_the_value() -> None:
    record = iotbt_e1_pixels([RED], brightness=50)[9:]
    assert record == bytes((0, 0, 100, 50, 100))
    with pytest.raises(ValueError):
        iotbt_e1_pixels([])
    with pytest.raises(ValueError):
        iotbt_e1_pixels([(1, 2)])


def test_stretch() -> None:
    assert stretch((RED, BLUE), 4) == (RED, RED, BLUE, BLUE)
    with pytest.raises(ValueError):
        stretch((RED,) * 5, 4)
    with pytest.raises(ValueError):
        stretch((), 4)


def test_playlist_matches_the_app() -> None:
    christmas = mood_named("Christmas 1").command(100)
    first = iotbt_e1_animation(
        christmas.model,
        christmas.colors,
        brightness=100,
        speed=christmas.speed,
        density=christmas.density,
        direction=christmas.direction,
        model_expand=christmas.model_expand,
        hsv=christmas.hsv,
    )
    assert first.hex().upper() == CHRISTMAS_1
    payload = iotbt_e1_playlist([(first, 60), (bytes.fromhex(CUSTOM), 60)])
    assert payload.hex().upper() == (
        "E1020002" + "23" + CHRISTMAS_1 + "003C" + "27" + CUSTOM + "003C"
    )
    assert iotbt_e1_playlist([(first, 123)])[-2:] == bytes.fromhex("007B")


def test_playlist_is_checked() -> None:
    with pytest.raises(ValueError):
        iotbt_e1_playlist([])
    with pytest.raises(ValueError):
        iotbt_e1_playlist([(bytes.fromhex(CUSTOM), 60)] * 17)
    with pytest.raises(ValueError):
        iotbt_e1_playlist([(b"\xe1\x03\x00", 60)])
    with pytest.raises(ValueError):
        iotbt_e1_playlist([(bytes.fromhex(CUSTOM), 0)])


# -- Home Assistant actions ---------------------------------------------------

from pathlib import Path  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from fake_homeassistant import FakeStore, HomeAssistantError, install  # noqa: E402
from test_library import call, segment_light, sent_e1  # noqa: E402


@pytest.fixture
def ha(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setattr(FakeStore, "saved", {})
    return install(monkeypatch)


@pytest.mark.asyncio
async def test_set_pixels_sends_the_frame(ha: SimpleNamespace, tmp_path: Path) -> None:
    coordinator, fake, light = await segment_light(ha, tmp_path)
    fake.writes.clear()
    await call(
        light, ha, "set_pixels", colors=my_diy_points(), mode="flowing", direction="left"
    )
    payload = sent_e1(fake, 0x04)[8:]
    # Integration sends play frames (flag 00), the same as playing a saved drawing.
    assert payload.hex().upper() == MY_DIY
    assert coordinator.pixels is not None
    assert coordinator.segment_colors() is None

    await call(light, ha, "set_pixels", colors=[[255, 0, 0], [0, 0, 255]], brightness=128)
    payload = sent_e1(fake, 0x04)[8:]
    assert payload[3] == 0 and payload[8] == 29
    assert payload[9:14] == bytes((0, 0, 100, 50, 100))
    assert payload[-5:] == bytes((0, 120, 100, 50, 100))

    with pytest.raises(HomeAssistantError):
        await call(light, ha, "set_pixels", colors=[[255, 0, 0]] * 30)


@pytest.mark.asyncio
async def test_saved_drawing_replays(ha: SimpleNamespace, tmp_path: Path) -> None:
    coordinator, fake, light = await segment_light(ha, tmp_path)
    await call(light, ha, "set_pixels", colors=my_diy_points(), mode="accumulate")
    original = sent_e1(fake, 0x04)
    await call(light, ha, "save_effect", name="Doodle")
    light._async_update_attrs()
    assert "Doodle" in light._attr_effect_list

    await light.async_turn_on(rgb_color=(0, 255, 0))
    assert coordinator.pixels is None
    fake.writes.clear()
    await light.async_turn_on(effect="Doodle")
    assert sent_e1(fake, 0x04)[8:] == original[8:]
    light._async_update_attrs()
    assert light._attr_effect == "Doodle"


@pytest.mark.asyncio
async def test_play_playlist(ha: SimpleNamespace, tmp_path: Path) -> None:
    coordinator, fake, light = await segment_light(ha, tmp_path)
    await coordinator.async_set_animation("Wave", speed=80)
    await call(light, ha, "save_effect", name="My wave")
    fake.writes.clear()
    await call(
        light,
        ha,
        "play_playlist",
        steps=[
            {"effect": "Christmas 1", "duration": 60},
            {"effect": "Meteor", "duration": "00:02:03"},
            {"effect": "My wave", "duration": 5},
        ],
        brightness=255,
    )
    payload = sent_e1(fake, 0x02)[8:]
    assert payload[:4] == bytes((0xE1, 0x02, 0x00, 3))
    assert payload[5 : 5 + 0x23].hex().upper() == CHRISTMAS_1
    assert payload[5 + 0x23 : 7 + 0x23] == bytes.fromhex("003C")
    assert bytes.fromhex("007B") in payload and payload[-2:] == bytes.fromhex("0005")
    assert coordinator.animation is None

    with pytest.raises(HomeAssistantError):
        await call(light, ha, "play_playlist", steps=[{"effect": "Rainbow", "duration": 5}])


@pytest.mark.asyncio
async def test_set_brightness_keeps_pixels_and_poll_clears_on_white(
    ha: SimpleNamespace, tmp_path: Path
) -> None:
    coordinator, fake, light = await segment_light(ha, tmp_path)
    points = my_diy_points()
    await call(light, ha, "set_pixels", colors=points, mode="flowing", direction="left")
    assert coordinator.client.pixels is not None
    assert coordinator.client.pixels.brightness == 100
    fake.writes.clear()

    await light.async_turn_on(brightness=102)
    payload = sent_e1(fake, 0x04)[8:]
    assert not any(data[8:10] == b"\xe1\x03" for _u, data, _r in fake.writes)
    assert payload == iotbt_e1_pixels(
        stretch(points, 29), mode=1, direction=2, density=80, speed=50, brightness=40
    )
    assert coordinator.client.pixels is not None
    assert coordinator.client.pixels.brightness == 40

    # When the lamp leaves pixel mode (e.g. external switch to white mode), pixels clear.
    fake.state = bytes.fromhex("ea810100aa0923256f32f0006464006405001dffffffff01000000")
    await coordinator.client.query_state(response_timeout=0.5)
    assert coordinator.client.pixels is None


SCRIBBLE_STATE = bytes.fromhex("ea810100aa0923660528f0006464006405001dffffffff01000000")


@pytest.mark.asyncio
async def test_drawing_state_keeps_control_and_saves(
    ha: SimpleNamespace, tmp_path: Path
) -> None:
    coordinator, fake, light = await segment_light(ha, tmp_path)
    await call(
        light, ha, "set_pixels", colors=my_diy_points(), mode="twinkling_stars_breathe"
    )
    # The lamp reports the drawing with byte 7 = 0x66 (seen on hardware).
    fake.state = SCRIBBLE_STATE
    await coordinator.client.query_state(response_timeout=0.5)
    assert coordinator.client.resolution.codec == "iotbt-ea81"
    assert coordinator.client.pixels is not None
    light._async_update_attrs()
    assert light._attr_effect_list

    await call(light, ha, "save_effect", name="Christmas Twinkle")
    light._async_update_attrs()
    assert "Christmas Twinkle" in light._attr_effect_list

    # Still controllable: a plain color goes out and the drawing is forgotten.
    fake.writes.clear()
    await light.async_turn_on(rgb_color=(0, 255, 0))
    assert sent_e1(fake, 0x03)
    fake.state = bytes.fromhex("ea810100aa0923240150f0786464006405001dffffffff01000000")
    await coordinator.client.query_state(response_timeout=0.5)
    assert coordinator.client.pixels is None


@pytest.mark.asyncio
async def test_unreadable_state_gives_a_clear_error(ha: SimpleNamespace, tmp_path: Path) -> None:
    coordinator, fake, light = await segment_light(ha, tmp_path)
    unknown = bytearray(SCRIBBLE_STATE)
    unknown[4] = 0xFE  # an unknown product in an unknown mode
    unknown[7] = 0x61
    fake.state = bytes(unknown)
    await coordinator.client.query_state(response_timeout=0.5)
    assert coordinator.client.resolution.codec == "unresolved-ea81"
    with pytest.raises(HomeAssistantError) as err:
        await light.async_turn_on(rgb_color=(255, 0, 0))
    assert err.value.translation_key == "control_locked"


# Captured from product 170 on 2026-12-07: a two-step playlist, then red, green
# and blue on the remote (all three gave this same frame).
PLAYLIST_STATE = bytes.fromhex("ea810100aa0923600350f0006464006405001dffffffff01000000")
REMOTE_COLOR_STATE = bytes.fromhex("ea810100aa0923256e50f000643b000005001dffffffff01000000")


async def _report(coordinator: object, fake: object, light: object, frame: bytes) -> None:
    fake.state = frame  # type: ignore[attr-defined]
    coordinator.data = await coordinator._async_update_data()  # type: ignore[attr-defined]
    light._async_update_attrs()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_unnamed_drawing_and_playlist_show_no_effect(
    ha: SimpleNamespace, tmp_path: Path
) -> None:
    coordinator, fake, light = await segment_light(ha, tmp_path)
    await call(light, ha, "set_pixels", colors=my_diy_points(), mode="static")
    await _report(coordinator, fake, light, SCRIBBLE_STATE)
    assert light._attr_effect is None
    assert light._attr_rgb_color is None
    assert light._attr_effect_list

    await call(light, ha, "play_playlist", steps=[{"effect": "Christmas 1", "duration": 5}])
    await _report(coordinator, fake, light, PLAYLIST_STATE)
    assert coordinator.client.resolution.codec == "iotbt-ea81"
    assert not any("0x60" in note for note in coordinator.client.resolution.notes)
    assert light._attr_effect is None
    assert light._attr_rgb_color is None


@pytest.mark.asyncio
async def test_remote_color_clears_the_painted_effect_and_color(
    ha: SimpleNamespace, tmp_path: Path
) -> None:
    coordinator, fake, light = await segment_light(ha, tmp_path)
    await light.async_turn_on(effect="Rainbow")
    await _report(
        coordinator,
        fake,
        light,
        bytes.fromhex("ea810100aa0923240150f0786464006405001dffffffff01000000"),
    )
    assert light._attr_effect == "Rainbow"

    await _report(coordinator, fake, light, REMOTE_COLOR_STATE)
    assert light._attr_effect == "off"
    # The remote's color isn't in the frame; bytes 11-13 still hold HA's last one.
    assert light._attr_rgb_color is None
    assert light._attr_is_on is True
