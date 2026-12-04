"""Less common coordinator paths: defaults, guards and pushed-state handling."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fake_homeassistant import install
from test_curtain_ha import make_curtain, make_dx23012

from custom_components.surplife_ble.core.models import LightState


@pytest.fixture
def ha(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    return install(monkeypatch)


@pytest.mark.asyncio
async def test_commands_default_to_full_brightness(ha: SimpleNamespace) -> None:
    coordinator, _fake = await make_dx23012(ha)
    coordinator._request_confirmation = MagicMock()
    coordinator._async_command = AsyncMock(return_value=LightState(assumed=False))
    await coordinator.async_set_rgb((255, 0, 0), None)
    await coordinator.async_set_white(None)
    await coordinator.async_set_brightness(None)
    calls = coordinator._async_command.await_args_list
    sent = [call.args for call in calls]
    assert calls[0].kwargs == {"brightness": 100}
    assert sent[1] == ("set_white", 100)
    assert sent[2] == ("set_brightness", 100)


@pytest.mark.asyncio
async def test_assumed_brightness_keeps_or_clears_the_assumed_color(ha: SimpleNamespace) -> None:
    coordinator, _fake = await make_dx23012(ha)
    coordinator._request_confirmation = MagicMock()
    coordinator._async_command = AsyncMock(
        return_value=LightState(rgb=(255, 0, 0), brightness=128, white=0, assumed=True)
    )
    await coordinator.async_set_brightness(128)
    assert coordinator._assumed_rgb == (255, 0, 0)
    coordinator._async_command = AsyncMock(return_value=LightState(white=200, assumed=True))
    await coordinator.async_set_brightness(128)
    assert coordinator._assumed_rgb is None
    assert coordinator._request_confirmation.call_count == 2


@pytest.mark.asyncio
async def test_power_on_before_pixels_playlists_and_moods(ha: SimpleNamespace) -> None:
    coordinator, _fake = await make_dx23012(ha)
    coordinator.async_set_power = AsyncMock()
    coordinator._async_command = AsyncMock()
    coordinator.async_send_animation = AsyncMock()
    coordinator.data.power = False
    await coordinator.async_set_pixels(MagicMock())
    await coordinator.async_play_playlist([])
    assert coordinator.async_set_power.await_count == 2

    coordinator.data.brightness = 255
    await coordinator.async_set_mood(ha.light.MOOD_NAMES[0])
    assert coordinator.async_send_animation.await_args.args[0].brightness == 100


@pytest.mark.asyncio
async def test_pixels_points_and_segment_colors_without_data(ha: SimpleNamespace) -> None:
    coordinator, _fake = await make_dx23012(ha)
    coordinator.data.power = False
    assert coordinator.pixels is None
    coordinator.data = LightState(power=True, rgb=None, white=0)
    assert coordinator.segment_colors() is None
    client = coordinator.client
    coordinator.client = None
    assert coordinator.point_count > 0
    await coordinator._async_reset_connection()  # nothing to reset
    coordinator.client = client


@pytest.mark.asyncio
async def test_pushed_states_fire_listeners_once_per_change(ha: SimpleNamespace) -> None:
    coordinator, _fake = await make_dx23012(ha)
    coordinator._push_quiet_until = 0
    kinds: list[str] = []
    remove = coordinator.async_add_external_listener(kinds.append)
    same = LightState(power=coordinator.data.power, raw_hex=coordinator.data.raw_hex)
    coordinator.client.accept_pushed_state = MagicMock(return_value=same)
    coordinator._async_handle_packet(b"\x00")
    assert kinds == []
    changed = LightState(power=coordinator.data.power, rgb=(1, 2, 3), raw_hex="ff")
    coordinator.client.accept_pushed_state = MagicMock(return_value=changed)
    coordinator._async_handle_packet(b"\x00")
    assert kinds == ["changed"]
    remove()
    assert coordinator._external_listeners == []


@pytest.mark.asyncio
async def test_curtain_speed_reuses_the_reported_speed(ha: SimpleNamespace) -> None:
    coordinator, _fake = await make_curtain(ha)
    coordinator.data.speed = 120
    assert coordinator._curtain_speed() == 100


@pytest.mark.asyncio
async def test_a_poll_without_a_repeatable_state_fails(ha: SimpleNamespace) -> None:
    coordinator, _fake = await make_dx23012(ha)
    client = coordinator.client
    coordinator._async_get_client = AsyncMock(return_value=client)
    client.query_state = AsyncMock(return_value=None)
    with pytest.raises(Exception, match="supported state"):
        await coordinator._async_poll()
    client.query_state = AsyncMock(return_value=LightState())
    client.resolution.repeatable = False
    with pytest.raises(Exception, match="repeated"):
        await coordinator._async_poll()


@pytest.mark.asyncio
async def test_strip_profile_query_failures_are_ignored(ha: SimpleNamespace) -> None:
    coordinator, _fake = await make_dx23012(ha)
    client = coordinator.client
    coordinator._strip_profile_attempted = False
    client.strip_profile = None
    client.query_strip_profile = AsyncMock(side_effect=TimeoutError)
    await coordinator._async_fetch_strip_profile(client)
    coordinator._strip_profile_attempted = False
    client.query_strip_profile = AsyncMock(return_value=MagicMock())
    await coordinator._async_fetch_strip_profile(client)
    client.query_strip_profile.assert_awaited_once()
