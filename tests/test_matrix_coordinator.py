"""Matrix coordinator tests using the bundled fake Home Assistant modules."""

from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fake_homeassistant import FakeEntry, FakeHass, install
from PIL import Image
from test_matrix_client import FakeBleak

from custom_components.surplife_ble.core import matrix_gif
from custom_components.surplife_ble.core import matrix_protocol as matrix


class MatrixEntry(FakeEntry):
    data = {
        "address": "DEVICE",
        "device_type": "matrix",
        "matrix_width": 32,
        "matrix_height": 16,
        "matrix_product_id": 0x0205,
    }


class TaskHass(FakeHass):
    def __init__(self) -> None:
        super().__init__()
        self.created: list[asyncio.Task[Any]] = []

    def async_create_task(self, coroutine: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coroutine)
        self.created.append(task)
        return task


@pytest.fixture
def ha(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    return install(monkeypatch)


async def _coordinator(
    ha: SimpleNamespace,
    *,
    options: dict[str, Any] | None = None,
    cached: bool = True,
) -> tuple[Any, FakeBleak, list[FakeBleak]]:
    hass = TaskHass()
    entry = MatrixEntry(options)
    coordinator = ha.coordinator.SurplifeCoordinator(hass, entry)
    coordinator._ble_device = object()
    created: list[FakeBleak] = []

    async def factory(_device: object) -> FakeBleak:
        fake = FakeBleak(cached=cached)
        created.append(fake)
        return fake

    coordinator._async_client_factory = factory
    ha.coordinator.bluetooth.async_ble_device_from_address = lambda *_a, **_k: object()
    return coordinator, created[0] if created else FakeBleak(), created


async def _connected(
    ha: SimpleNamespace,
    *,
    options: dict[str, Any] | None = None,
) -> tuple[Any, FakeBleak, list[FakeBleak]]:
    coordinator, _placeholder, created = await _coordinator(ha, options=options)
    coordinator._matrix_sleep = _no_sleep
    state = await coordinator._async_update_data()
    assert state is not None
    coordinator.data = state
    coordinator.last_update_success = True

    async def refresh() -> None:
        coordinator.data = await coordinator._async_update_data()
        coordinator.last_update_success = True

    coordinator.async_refresh = refresh
    return coordinator, created[0], created


async def _no_sleep(_delay: float) -> None:
    return None


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 20), (255, 0, 0)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_matrix_coordinator_connects_without_polling_and_updates_geometry(
    ha: SimpleNamespace,
) -> None:
    coordinator, fake, created = await _connected(ha)
    assert coordinator._poll_interval() is None
    assert coordinator.keep_connected
    assert not coordinator.on_demand
    assert coordinator.is_matrix
    assert not coordinator.is_curtain
    assert coordinator.matrix_grid_size == (32, 16)
    assert coordinator.data.power is True
    assert coordinator.data.brightness == round(80 * 255 / 100)
    assert len(created) == 1
    assert len(fake.writes) == 3


@pytest.mark.asyncio
async def test_twenty_actions_use_one_session_and_lock(ha: SimpleNamespace) -> None:
    coordinator, fake, created = await _connected(ha)
    writes_before = len(fake.writes)
    for index in range(5):
        await coordinator.async_set_brightness(100 + index)
        await coordinator.async_set_matrix_speed(10 + index)
        await coordinator.async_set_power(index % 2 == 0)
        await coordinator.async_set_matrix_clock(index)
    await coordinator.async_set_matrix_speed(55)
    assert len(created) == 1
    assert fake.max_active_writes == 1
    assert len(fake.writes) > writes_before
    assert coordinator.matrix_speed == 55
    assert coordinator.matrix_clock_style == 4


@pytest.mark.asyncio
async def test_matrix_media_upload_uses_executor_and_cache_hit(ha: SimpleNamespace) -> None:
    coordinator, fake, created = await _connected(ha, options={"matrix_scale_mode": "fit"})
    coordinator.data.power = False
    calls = 0
    original = ha.coordinator.encode_image

    def wrapped(*args: Any, **kwargs: Any) -> bytes:
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    with patch.object(ha.coordinator, "encode_image", wrapped):
        await coordinator.async_upload_matrix_media(_png(), "red.png")
    assert calls == 1
    assert len(created) == 1
    assert coordinator.data.power is True
    assert coordinator.matrix_media_active
    assert coordinator.matrix_media_title == "red.png"
    assert coordinator.matrix_has_cached_media
    assert coordinator._matrix_last_gif is not None
    report = matrix_gif.inspect_gif(coordinator._matrix_last_gif, width=32, height=16)
    assert report.ok
    speed_packets = [
        matrix.decode_frame(packet[1])[1]
        for packet in fake.writes
        if matrix.decode_frame(packet[1])[1].startswith(b"\x0a\xea\x07")
    ]
    assert speed_packets
    assert speed_packets[-1] == b"\x0a" + matrix.speed_command(100)
    assert (
        sum(matrix.decode_frame(packet[1])[1].startswith(b"\x0a\xe0\x32") for packet in fake.writes)
        == 0
    )


@pytest.mark.asyncio
async def test_matrix_media_upload_uses_explicit_speed(ha: SimpleNamespace) -> None:
    coordinator, fake, _created = await _connected(ha)
    await coordinator.async_set_matrix_speed(77)
    await coordinator.async_upload_matrix_media(_png(), "red.png")
    speed_packets = [
        matrix.decode_frame(packet[1])[1]
        for packet in fake.writes
        if matrix.decode_frame(packet[1])[1].startswith(b"\x0a\xea\x07")
    ]
    assert speed_packets
    assert speed_packets[-1] == b"\x0a" + matrix.speed_command(77)


@pytest.mark.asyncio
async def test_clock_and_reset_clear_active_media_and_validation_does_not_disconnect(
    ha: SimpleNamespace,
) -> None:
    coordinator, fake, _created = await _connected(ha)
    await coordinator.async_upload_matrix_media(_png(), "red.png")
    await coordinator.async_set_matrix_clock(2)
    assert coordinator.matrix_clock_style == 2
    assert not coordinator.matrix_media_active
    assert not coordinator.matrix_has_cached_media
    with pytest.raises(ValueError):
        await coordinator.async_set_matrix_speed(0)
    with pytest.raises(ValueError):
        await coordinator.async_set_matrix_clock(8)
    with pytest.raises(ValueError):
        await coordinator.async_upload_matrix_media(b"not-an-image", "bad")
    assert coordinator.client.connected
    assert fake.is_connected


@pytest.mark.asyncio
async def test_disconnect_listener_schedules_one_reconnect_and_reapply(
    ha: SimpleNamespace,
) -> None:
    coordinator, fake, created = await _connected(
        ha,
        options={"matrix_reapply_media": True},
    )
    await coordinator.async_upload_matrix_media(_png(), "red.png")
    assert len(created) == 1
    coordinator.client.mark_disconnected(fake)
    coordinator._schedule_matrix_reconnect()
    task = coordinator._matrix_reconnect_task
    assert task is not None
    assert len(coordinator.hass.created) == 1
    await task
    assert len(created) == 2
    assert coordinator.last_update_success
    assert coordinator.matrix_media_active
    reapply_speeds = [
        matrix.decode_frame(packet[1])[1]
        for packet in created[1].writes
        if matrix.decode_frame(packet[1])[1].startswith(b"\x0a\xea\x07")
    ]
    assert reapply_speeds
    assert reapply_speeds[-1] == b"\x0a" + matrix.speed_command(100)


@pytest.mark.asyncio
async def test_unload_cancels_reconnect_and_disconnects(ha: SimpleNamespace) -> None:
    coordinator, fake, _created = await _connected(ha)
    started = asyncio.Event()

    async def forever(_delay: float) -> None:
        started.set()
        await asyncio.Event().wait()

    coordinator._matrix_sleep = forever
    coordinator.is_ble_visible = lambda: False
    coordinator.last_update_success = False
    coordinator._schedule_matrix_reconnect()
    await started.wait()
    await coordinator.async_disconnect()
    assert coordinator._matrix_reconnect_task is None
    assert coordinator._matrix_closing
    assert not coordinator.client.connected


@pytest.mark.asyncio
async def test_matrix_property_fallbacks_and_non_matrix_rejections(
    ha: SimpleNamespace,
) -> None:
    normal = ha.coordinator.SurplifeCoordinator(TaskHass(), FakeEntry())
    assert normal.matrix_grid_size == (1, 1)
    assert normal.curtain_percent() == 100
    assert normal.matrix_speed == 100
    with pytest.raises(ValueError, match="not a Matrix"):
        await normal.async_upload_matrix_media(_png(), "red.png")
    normal._async_matrix_disconnected()
    with pytest.raises(ValueError):
        await normal.async_set_matrix_speed(0)
    with pytest.raises(ValueError):
        await normal.async_set_matrix_clock(8)

    coordinator, _fake, _created = await _connected(ha, options={"matrix_scale_mode": "bad"})
    with pytest.raises(ValueError, match="segments"):
        await coordinator.async_set_segments([(1, 2, 3)], 255)
    assert coordinator.animation is None
    assert coordinator.point_count > 0
    assert coordinator.curtain_percent() == 100
    coordinator._matrix_sleep = AsyncMock(return_value=None)
    await coordinator.async_upload_matrix_media(_png(), "fallback.png")
    assert coordinator.matrix_media_active


@pytest.mark.asyncio
async def test_matrix_poll_and_command_failures_disconnect_without_retry(
    ha: SimpleNamespace,
) -> None:
    coordinator, fake, _created = await _connected(ha)
    coordinator.client.query_state = AsyncMock(return_value=None)
    with pytest.raises(ha.coordinator.UpdateFailed, match="did not report"):
        await coordinator._async_poll()
    coordinator.client.query_state = AsyncMock(side_effect=RuntimeError("broken"))
    coordinator._matrix_closing = True
    with pytest.raises(ha.coordinator.UpdateFailed, match="broken"):
        await coordinator._async_update_data()
    coordinator.client.set_power = AsyncMock(side_effect=RuntimeError("command broken"))
    with pytest.raises(RuntimeError, match="command broken"):
        await coordinator.async_set_power(True)
    assert not fake.is_connected


@pytest.mark.asyncio
async def test_matrix_reapply_skips_and_reports_failure(ha: SimpleNamespace) -> None:
    coordinator, _fake, _created = await _connected(ha)
    assert await coordinator._async_matrix_reapply() is True
    coordinator._matrix_media_active = True
    coordinator._matrix_last_gif = b"gif"
    coordinator.config_entry.options["matrix_reapply_media"] = True
    coordinator._async_command = AsyncMock(side_effect=RuntimeError("upload failed"))
    assert await coordinator._async_matrix_reapply() is False


@pytest.mark.asyncio
async def test_reconnect_loop_reports_unexpected_exception_and_backs_off(
    ha: SimpleNamespace,
) -> None:
    coordinator, _fake, _created = await _connected(ha)
    coordinator.async_refresh = AsyncMock(side_effect=RuntimeError("refresh failed"))

    async def stop_after_backoff(_delay: float) -> None:
        coordinator._matrix_closing = True

    coordinator._matrix_sleep = stop_after_backoff
    await coordinator._async_matrix_reconnect_loop()
    assert coordinator._matrix_failures == 0
    assert coordinator._matrix_reapply_failures == 1
    coordinator._matrix_closing = True
    coordinator._async_matrix_disconnected()


@pytest.mark.asyncio
async def test_reconnect_loop_stops_after_three_failed_connection_attempts(
    ha: SimpleNamespace,
) -> None:
    coordinator, _fake, _created = await _connected(ha)
    coordinator._matrix_failures = 2
    coordinator.last_update_success = False
    coordinator.async_refresh = AsyncMock(return_value=None)
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)
        coordinator._matrix_closing = True

    coordinator._matrix_sleep = sleep
    assert coordinator.device_available is False
    await coordinator._async_matrix_reconnect_loop()
    assert delays == []
    assert coordinator._matrix_failures == 3
    assert coordinator._matrix_reconnect_stopped is True
    assert coordinator.device_available is True
    issue = ha.raised_issues["matrix_reconnect_stopped_entry1"]
    assert issue["translation_key"] == "matrix_reconnect_stopped"
    assert issue["translation_placeholders"] == {"name": "Test curtain", "attempts": "3"}


@pytest.mark.asyncio
async def test_reconnect_loop_stops_after_unexpected_disconnected_errors(
    ha: SimpleNamespace,
) -> None:
    coordinator, _placeholder, _created = await _coordinator(ha)
    coordinator.async_refresh = AsyncMock(side_effect=RuntimeError("refresh failed"))
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)

    coordinator._matrix_sleep = sleep
    await coordinator._async_matrix_reconnect_loop()
    assert delays == [15.0, 30.0]
    assert coordinator._matrix_failures == 3
    assert coordinator._matrix_reconnect_stopped is True
    assert "matrix_reconnect_stopped_entry1" in ha.raised_issues


@pytest.mark.asyncio
async def test_reconnect_loop_cools_down_after_connected_unexpected_errors(
    ha: SimpleNamespace,
) -> None:
    coordinator, _fake, _created = await _connected(ha)
    coordinator._matrix_reapply_failures = 2
    coordinator.async_refresh = AsyncMock(side_effect=RuntimeError("refresh failed"))
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)
        coordinator._matrix_closing = True

    coordinator._matrix_sleep = sleep
    await coordinator._async_matrix_reconnect_loop()
    assert delays == [900.0]
    assert coordinator._matrix_reapply_failures == 0
    assert coordinator._matrix_reconnect_stopped is False


@pytest.mark.asyncio
async def test_reconnect_stops_after_three_connection_attempts_and_command_resets(
    ha: SimpleNamespace,
) -> None:
    coordinator, _placeholder, created = await _coordinator(ha)
    coordinator._matrix_sleep = _no_sleep

    async def refresh() -> None:
        coordinator.data = await coordinator._async_update_data()
        coordinator.last_update_success = True

    coordinator.async_refresh = refresh
    original_factory = coordinator._async_client_factory
    fail_connects = True

    async def factory(device: object) -> FakeBleak:
        fake = await original_factory(device)
        if fail_connects:

            async def failing_connect() -> bool:
                raise TimeoutError("handshake timed out")

            fake.connect = failing_connect  # type: ignore[method-assign]
        return fake

    coordinator._async_client_factory = factory
    coordinator._schedule_matrix_reconnect()
    task = coordinator._matrix_reconnect_task
    assert task is not None
    await task
    assert len(created) == 3
    assert coordinator._matrix_failures == 3
    assert coordinator._matrix_reconnect_stopped is True
    assert "matrix_reconnect_stopped_entry1" in ha.raised_issues

    tasks_before = len(coordinator.hass.created)
    coordinator._schedule_matrix_reconnect()
    assert len(coordinator.hass.created) == tasks_before

    coordinator._matrix_reapply_failures = 2
    with pytest.raises(ha.coordinator.ConnectionFailed):
        await coordinator.async_set_power(True)
    assert len(created) == 4
    assert coordinator._matrix_reconnect_stopped is True
    assert coordinator._matrix_reapply_failures == 2
    assert "matrix_reconnect_stopped_entry1" in ha.raised_issues

    fail_connects = False
    await coordinator.async_set_power(True)
    assert len(created) == 5
    assert coordinator._matrix_failures == 0
    assert coordinator._matrix_reapply_failures == 0
    assert coordinator._matrix_reconnect_stopped is False
    assert "matrix_reconnect_stopped_entry1" not in ha.raised_issues


@pytest.mark.asyncio
async def test_successful_handshake_keeps_reapply_failure_counter(ha: SimpleNamespace) -> None:
    coordinator, _fake, _created = await _connected(ha)
    coordinator._matrix_failures = 2
    coordinator._matrix_reapply_failures = 2
    coordinator._async_matrix_connected()
    assert coordinator._matrix_failures == 0
    assert coordinator._matrix_reapply_failures == 2


@pytest.mark.asyncio
async def test_reconnect_loop_waits_for_route_without_spending_attempts(
    ha: SimpleNamespace,
) -> None:
    coordinator, _fake, _created = await _connected(ha)
    coordinator._matrix_failures = 3
    coordinator.is_ble_visible = lambda: False
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)
        coordinator._matrix_closing = True

    coordinator._matrix_sleep = sleep
    await coordinator._async_matrix_reconnect_loop()
    assert delays == [60.0]
    assert coordinator._matrix_failures == 0


@pytest.mark.asyncio
async def test_repeated_reapply_failures_enter_cooldown(ha: SimpleNamespace) -> None:
    coordinator, _fake, _created = await _connected(ha)
    coordinator._matrix_reapply_failures = 2
    coordinator.last_update_success = True
    coordinator.async_refresh = AsyncMock(return_value=None)
    coordinator._async_matrix_reapply = AsyncMock(return_value=False)
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)
        coordinator._matrix_closing = True

    coordinator._matrix_sleep = sleep
    await coordinator._async_matrix_reconnect_loop()
    assert delays == [900.0]
    assert coordinator._matrix_reapply_failures == 0
    assert coordinator._matrix_failures == 0


def test_backoff_is_bounded_and_deterministic(ha: SimpleNamespace) -> None:
    assert [ha.coordinator.matrix_backoff_delay(i) for i in (1, 2, 3, 10)] == [
        15.0,
        30.0,
        60.0,
        300.0,
    ]
