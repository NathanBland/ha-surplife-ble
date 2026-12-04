"""The Surplife app's scenes ("moods") on symphony segment lamps."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fake_homeassistant import FakeStore, HomeAssistantError, install
from test_library import call, segment_light, sent_e1

from custom_components.surplife_ble.core import library as core
from custom_components.surplife_ble.core.animations import ANIMATION_NAMES, animation_named
from custom_components.surplife_ble.core.curtain_c2 import effect_list as curtain_effects
from custom_components.surplife_ble.core.moods import (
    CATEGORIES,
    MOOD_NAMES,
    MOODS,
    hsv_to_rgb,
    mood_named,
)
from custom_components.surplife_ble.core.presets import PRESET_NAMES
from custom_components.surplife_ble.core.protocol import iotbt_e1_animation

CAPTURES = json.loads((Path(__file__).parent / "fixtures" / "app_scenes.json").read_text())


@pytest.fixture
def ha(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setattr(FakeStore, "saved", {})
    return install(monkeypatch)


def encode(command) -> bytes:
    return iotbt_e1_animation(
        command.model,
        command.colors,
        background=command.background,
        brightness=command.brightness,
        speed=command.speed,
        density=command.density,
        direction=command.direction,
        model_expand=command.model_expand,
        hsv=command.hsv,
    )


def test_every_mood_matches_the_app_bytes() -> None:
    assert len(CAPTURES) == len(MOODS) == 101
    for capture in CAPTURES:
        # The app sends scenes at brightness 100.
        assert encode(mood_named(capture["name"]).command(100)).hex().upper() == capture[
            "payload"
        ], capture["name"]


def test_mood_names_are_unique_and_do_not_shadow_builtins() -> None:
    lowered = [name.lower() for name in MOOD_NAMES]
    assert len(set(lowered)) == len(lowered)
    builtins = {name.lower() for name in (*PRESET_NAMES, *ANIMATION_NAMES, *curtain_effects())}
    assert not builtins & set(lowered)
    assert "Warning (scene)" in MOOD_NAMES and "Candy Cane (scene)" in MOOD_NAMES
    assert {mood.category for mood in MOODS} == set(CATEGORIES)
    assert all(name == name.strip() for name in MOOD_NAMES)


def test_mood_brightness_is_clamped() -> None:
    mood = mood_named("Christmas 1")
    assert mood.command(0).brightness == 1
    assert mood.command(250).brightness == 100
    assert encode(mood.command(40))[3] == 40
    assert hsv_to_rgb((120, 100, 100)) == (0, 255, 0)


def test_hsv_records_are_checked() -> None:
    with pytest.raises(ValueError):
        iotbt_e1_animation(1, [], hsv=[])
    with pytest.raises(ValueError):
        iotbt_e1_animation(1, [], hsv=[(1, 2)])
    assert iotbt_e1_animation(1, [], hsv=[(400, 200, 200)])[-4:] == bytes(
        (0xA1, (359 << 7 | 100) >> 8, (359 << 7 | 100) & 0xFF, 100)
    )


def test_static_animations_from_the_custom_scene_editor() -> None:
    assert animation_named("Static fill").model == 102
    assert animation_named("Static gradient").model == 101


def test_saved_moods_keep_their_hsv_records() -> None:
    command = mood_named("Starry Night Sky").command(70)
    params = core.animation_params(command)
    assert params["hsv"] == [list(record) for record in command.hsv]
    assert core.animation_from_params(json.loads(json.dumps(params))) == command
    with pytest.raises(core.LibraryError):
        core.animation_from_params({**params, "hsv": [[360, 0, 0]]})
    with pytest.raises(core.LibraryError):
        core.animation_from_params({**params, "hsv": [[1, 2]]})
    turkey = core.animation_params(mood_named("Turkey party").command())
    assert core.animation_from_params(turkey).direction == 6


@pytest.mark.asyncio
async def test_light_plays_a_mood(ha: SimpleNamespace, tmp_path: Path) -> None:
    coordinator, fake, light = await segment_light(ha, tmp_path)
    light._async_update_attrs()
    assert "Christmas 1" in light._attr_effect_list
    assert light._attr_effect_list.index("Christmas 1") > light._attr_effect_list.index("Warning")

    fake.writes.clear()
    await light.async_turn_on(effect="Christmas 1", brightness=255)
    capture = next(c for c in CAPTURES if c["name"] == "Christmas 1")
    assert sent_e1(fake, 0x01)[8:].hex().upper() == capture["payload"]
    light._async_update_attrs()
    assert light._attr_effect == "Christmas 1"

    await light.async_turn_on(effect="Warning (scene)", brightness=128)
    payload = sent_e1(fake, 0x01)[8:]
    assert payload[3] == 50 and payload[4] == 14


@pytest.mark.asyncio
async def test_moods_can_be_saved_but_not_shadowed(ha: SimpleNamespace, tmp_path: Path) -> None:
    coordinator, fake, light = await segment_light(ha, tmp_path)
    await light.async_turn_on(effect="Dreamland", brightness=255)
    original = sent_e1(fake, 0x01)
    await call(light, ha, "save_effect", name="My dream")
    with pytest.raises(HomeAssistantError):
        await call(light, ha, "save_effect", name="dreamland")
    await light.async_turn_on(rgb_color=(0, 255, 0))
    fake.writes.clear()
    await light.async_turn_on(effect="My dream")
    assert sent_e1(fake, 0x01)[10:] == original[10:]


def test_an_unknown_mood_is_a_value_error() -> None:
    with pytest.raises(ValueError, match="unknown mood"):
        mood_named("Not a mood")
