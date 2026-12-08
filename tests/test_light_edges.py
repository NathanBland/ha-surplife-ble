"""Less common paths of the light entity: errors, attributes and other light types."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import voluptuous as vol
from fake_homeassistant import FakeEntry, FakeStore, HomeAssistantError, install
from test_curtain_ha import make_curtain, make_dx23012
from test_library import call, segment_light

from custom_components.surplife_ble.core.models import StripProfile


@pytest.fixture
def ha(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setattr(FakeStore, "saved", {})
    return install(monkeypatch)


def test_durations_reject_bad_strings(ha: SimpleNamespace) -> None:
    seconds = ha.light._seconds
    assert seconds("1:30") == 90
    for bad in (True, "a:b", "1:2:3:4", "-1"):
        with pytest.raises(vol.Invalid):
            seconds(bad)


@pytest.mark.asyncio
async def test_attributes_follow_the_strip_profile_and_flags(ha: SimpleNamespace) -> None:
    coordinator, _fake = await make_dx23012(ha)
    light = ha.light.SurplifeLight(coordinator, FakeEntry())
    assert light.available == coordinator.device_available
    client = coordinator.client
    client.strip_profile = StripProfile(48, 6, 1, 2, 0, 0)
    client.resolution.capabilities.add("experimental")
    light._async_update_attrs()
    attributes = light._attr_extra_state_attributes
    assert attributes["segment_count"] == 6
    assert attributes["led_count"] == 48
    assert attributes["experimental"] is True

    coordinator.data.product_id = None
    coordinator.advert_info = None
    coordinator.data.model_num = 0x10
    light._async_update_attrs()
    assert light._attr_device_info["model"] == "DX23012 (0x10)"
    coordinator.data.model_num = None
    light._async_update_attrs()
    assert light._attr_device_info["model"] == "DX23012"

    coordinator.data = None
    light._async_update_attrs()  # nothing to show before the first refresh


@pytest.mark.asyncio
async def test_the_color_is_shown_at_full_strength(ha: SimpleNamespace) -> None:
    coordinator, _fake = await make_dx23012(ha)
    light = ha.light.SurplifeLight(coordinator, FakeEntry())
    # The lamp reports blue at 59 % as (0, 0, 150); brightness is separate.
    coordinator.data.rgb = (0, 0, 150)
    coordinator.data.white = 0
    light._async_update_attrs()
    assert light._attr_rgb_color == (0, 0, 255)
    coordinator.data.rgb = (0, 0, 0)
    light._async_update_attrs()
    assert light._attr_rgb_color == (0, 0, 0)
    coordinator.data.rgb = None
    light._async_update_attrs()
    assert light._attr_rgb_color is None


@pytest.mark.asyncio
async def test_an_unknown_curtain_product_gets_a_generic_model(ha: SimpleNamespace) -> None:
    coordinator, _fake = await make_curtain(ha)
    light = ha.light.SurplifeLight(coordinator, FakeEntry())
    coordinator.data.product_id = 0x7FFF
    light._async_update_attrs()
    assert light._attr_device_info["model"].startswith("Curtain lights")


@pytest.mark.asyncio
async def test_turn_on_routes_effects_and_plain_requests(
    ha: SimpleNamespace, tmp_path: Path
) -> None:
    coordinator, _fake, light = await segment_light(ha, tmp_path)
    for name in ("async_set_preset", "async_set_animation", "async_set_rgb",
                 "async_set_brightness", "async_set_power"):
        setattr(coordinator, name, AsyncMock())
    coordinator.async_set_mood = AsyncMock(side_effect=ValueError("no mood"))
    preset = ha.light.PRESET_NAMES[0]
    animation = ha.light.ANIMATION_NAMES[0]
    mood = ha.light.MOOD_NAMES[0]
    await light.async_turn_on(effect=preset)
    await light.async_turn_on(effect=animation)
    with pytest.raises(HomeAssistantError):
        await light.async_turn_on(effect=mood)
    with pytest.raises(HomeAssistantError):
        await light.async_turn_on(effect="No such effect")
    light.rgb_color = None  # the fake LightEntity has no rgb_color property
    await light.async_turn_on(effect=ha.light.EFFECT_OFF)
    await light.async_turn_on(brightness=100)
    await light.async_turn_on()
    coordinator.async_set_preset.assert_awaited_once()
    coordinator.async_set_animation.assert_awaited_once()
    coordinator.async_set_rgb.assert_awaited_once()
    coordinator.async_set_brightness.assert_awaited_once()
    coordinator.async_set_power.assert_awaited_once_with(True)


@pytest.mark.asyncio
async def test_white_lamp_shows_no_effect(ha: SimpleNamespace, tmp_path: Path) -> None:
    _coordinator, _fake, light = await segment_light(ha, tmp_path)
    await light.async_turn_on(white=255)
    light._async_update_attrs()
    assert light._attr_effect == ha.light.EFFECT_OFF


@pytest.mark.asyncio
async def test_curtain_white_brightness_and_play_errors(ha: SimpleNamespace) -> None:
    coordinator, _fake = await make_curtain(ha)
    light = ha.light.SurplifeLight(coordinator, FakeEntry())
    coordinator.async_set_rgb = AsyncMock()
    coordinator.async_set_brightness = AsyncMock()
    coordinator.async_play_animation = AsyncMock(side_effect=TimeoutError("slow"))
    await light.async_turn_on(white=128)
    coordinator.async_set_rgb.assert_awaited_once_with((255, 255, 255), 128)
    await light.async_turn_on(brightness=128)
    coordinator.async_set_brightness.assert_awaited_once()
    with pytest.raises(HomeAssistantError):
        await call(light, ha, "play_animation")


@pytest.mark.asyncio
async def test_segment_services_report_errors(ha: SimpleNamespace, tmp_path: Path) -> None:
    coordinator, _fake, light = await segment_light(ha, tmp_path)
    coordinator.async_set_segments = AsyncMock(side_effect=RuntimeError("link"))
    with pytest.raises(HomeAssistantError):
        await call(light, ha, "set_segments", colors=[[255, 0, 0]])
    coordinator.async_set_animation = AsyncMock(side_effect=ValueError("bad"))
    with pytest.raises(HomeAssistantError):
        await call(light, ha, "set_animation", effect=ha.light.ANIMATION_NAMES[0])
    coordinator.async_play_playlist = AsyncMock(side_effect=RuntimeError("link"))
    with pytest.raises(HomeAssistantError):
        await call(
            light,
            ha,
            "play_playlist",
            steps=[{"effect": ha.light.ANIMATION_NAMES[0], "duration": 5}],
        )
    coordinator.client.resolution.capabilities.discard("segments")
    with pytest.raises(HomeAssistantError):
        await call(light, ha, "set_segments", colors=[[255, 0, 0]])


@pytest.mark.asyncio
async def test_lights_without_segments_refuse_symphony_services(
    ha: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    coordinator, _fake = await make_dx23012(ha)
    monkeypatch.setattr(ha.light, "_supports_segments", lambda _coordinator: False)
    light = ha.light.SurplifeLight(coordinator, FakeEntry())
    assert light._attr_effect_list is None
    assert light._library_kinds() == ()
    with pytest.raises(HomeAssistantError):
        await call(light, ha, "set_animation", effect=ha.light.ANIMATION_NAMES[0])
    with pytest.raises(HomeAssistantError):
        await call(light, ha, "set_pixels", colors=[[255, 0, 0]])
    with pytest.raises(HomeAssistantError):
        await call(
            light,
            ha,
            "play_playlist",
            steps=[{"effect": ha.light.ANIMATION_NAMES[0], "duration": 5}],
        )


@pytest.mark.asyncio
async def test_saved_effects_replay_with_a_brightness_and_report_errors(
    ha: SimpleNamespace, tmp_path: Path
) -> None:
    coordinator, _fake, light = await segment_light(ha, tmp_path)
    await coordinator.async_set_animation("Wave")
    await call(light, ha, "save_effect", name="Mine")
    await call(light, ha, "set_pixels", colors=[[255, 0, 0], [0, 0, 255]])
    await call(light, ha, "save_effect", name="Dots")
    coordinator.async_send_animation = AsyncMock()
    coordinator.async_set_pixels = AsyncMock()
    await light.async_turn_on(effect="Mine", brightness=128)
    assert coordinator.async_send_animation.await_args.args[0].brightness == 50
    await light.async_turn_on(effect="Dots", brightness=128)
    assert coordinator.async_set_pixels.await_args.args[0].brightness == 50
    coordinator.async_send_animation = AsyncMock(side_effect=RuntimeError("link"))
    with pytest.raises(HomeAssistantError):
        await light.async_turn_on(effect="Mine")

    # Segments that match no saved entry show no effect name.
    assert light._matching_saved_segments([(1, 2, 3)]) is None

    coordinator.library.async_delete = AsyncMock(side_effect=ha.light.LibraryError("busy"))
    with pytest.raises(HomeAssistantError):
        await call(light, ha, "delete_effect", name="Mine")
