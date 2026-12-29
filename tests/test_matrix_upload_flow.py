"""Deterministic tests for the Matrix handshake and upload state machine."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import datetime

import pytest

from custom_components.surplife_ble.core import matrix_protocol as matrix


def _status_inner(prefix: int, width: int = 32, height: int = 16) -> bytes:
    return bytes(
        [
            prefix,
            0xEA,
            0x81,
            0x00,
            0x02,
            0x05,
            0x06,
            0x23,
            0x00,
            0x00,
            0x32,
            0x00,
            0x00,
            0x00,
            0x32,
            0x00,
            0x00,
            width,
            height,
            0x02,
            0x00,
            0xDD,
            0x02,
            0x63,
            0x00,
        ]
    )


class FakeTransport:
    """Deliver scripted raw notifications after each wrapped write."""

    def __init__(self) -> None:
        self.written: list[bytes] = []
        self.script: list[Sequence[bytes] | None] = []
        self.session: matrix.MatrixSession | None = None

    async def write(self, packet: bytes) -> None:
        self.written.append(packet)
        if not self.script:
            return
        responses = self.script.pop(0)
        if responses is None or self.session is None:
            return
        response_framer = matrix.MatrixFramer()
        for inner in responses:
            self.session.feed_notification(response_framer.wrap(inner))

    def inner_writes(self) -> list[bytes]:
        return [matrix.decode_frame(packet)[1] for packet in self.written]


async def _initialized() -> tuple[FakeTransport, matrix.MatrixSession, list[float]]:
    transport = FakeTransport()
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    session = matrix.MatrixSession(
        transport,
        sleep=fake_sleep,
        response_timeout=5.0,
        init_second_timeout=3.0,
        upload_end_timeout=10.0,
        activation_ready_timeout=0.0,
    )
    transport.session = session
    transport.script = [
        None,
        None,
        [_status_inner(0x15), _status_inner(0x16)],
    ]
    await session.initialize(datetime(2026, 12, 28, 13, 14, 15))
    transport.script.clear()
    transport.written.clear()
    sleeps.clear()
    return transport, session, sleeps


@pytest.mark.asyncio
async def test_handshake_sends_exact_sequence_and_waits_for_both_statuses() -> None:
    transport, session, _sleeps = await _initialized()
    assert session.status == matrix.MatrixStatus(
        power=True,
        brightness=50,
        speed=50,
        width=32,
        height=16,
        product_id=0x0205,
    )
    # Re-run without clearing the recorded writes.
    transport = FakeTransport()
    session = matrix.MatrixSession(transport, init_second_timeout=3.0)
    transport.session = session
    transport.script = [None, None, [_status_inner(0x15), _status_inner(0x16)]]
    await session.initialize(datetime(2026, 12, 28, 13, 14, 15))
    inners = transport.inner_writes()
    assert inners[0] == b"\x0c"
    assert inners[1] == b"\x0a" + matrix.time_sync_command(datetime(2026, 12, 28, 13, 14, 15))
    assert inners[2] == b"\x0a\xea\x81\x8a\x8b\x59"


@pytest.mark.asyncio
async def test_handshake_fails_if_second_status_is_missing() -> None:
    transport = FakeTransport()
    session = matrix.MatrixSession(
        transport,
        init_second_timeout=0.0,
    )
    transport.session = session
    transport.script = [None, None, [_status_inner(0x15)]]
    with pytest.raises(TimeoutError, match="second EA 81"):
        await session.initialize(datetime(2026, 12, 28, 13, 14, 15))
    with pytest.raises(matrix.MatrixProtocolError, match="not initialized"):
        await session.power(True)


@pytest.mark.asyncio
async def test_power_and_brightness_wait_for_status_and_update_state() -> None:
    transport, session, _sleeps = await _initialized()
    transport.script = [
        [_status_inner(0x16)[:7] + b"\x24" + _status_inner(0x16)[8:]],
        [_status_inner(0x16)[:14] + b"\x63" + _status_inner(0x16)[15:]],
    ]
    assert (await session.power(False)).power is False
    assert (await session.brightness(99)).brightness == 99
    assert transport.inner_writes() == [
        b"\x0a" + matrix.power_command(False),
        b"\x0a" + matrix.brightness_command(99),
    ]


@pytest.mark.asyncio
async def test_cache_hit_activates_without_transfer() -> None:
    transport, session, sleeps = await _initialized()
    gif = b"GIF89a" + bytes(range(64))
    digest = matrix.gif_digest(gif)
    transport.script = [[b"\x15\xea\x05\x01"]]
    result = await session.upload_gif(gif, speed=60)
    assert result.cached is True
    assert result.digest == digest
    inners = transport.inner_writes()
    assert inners == [
        b"\x0a" + matrix.cache_check_command(digest),
        b"\x0a" + matrix.speed_command(60),
    ]
    assert not any(b"\xe0\x30" in inner or b"\xe0\x32" in inner for inner in inners)
    assert sleeps == [5.0]


@pytest.mark.asyncio
async def test_session_upload_defaults_to_speed_100() -> None:
    transport, session, _sleeps = await _initialized()
    gif = b"GIF89a" + bytes(range(32))
    transport.script = [[b"\x15\xea\x05\x01"]]
    await session.upload_gif(gif)
    assert transport.inner_writes()[-1] == b"\x0a" + matrix.speed_command(100)


@pytest.mark.asyncio
async def test_cache_miss_chunks_490_bytes_and_sends_complete_sequence() -> None:
    transport, session, sleeps = await _initialized()
    gif = bytes(range(256)) * 5 + bytes(100)
    digest = matrix.gif_digest(gif)
    meta = matrix.gif_metadata(len(gif), digest)
    blob = matrix.content_blob(digest, meta, gif)
    assert len(blob) > 2 * matrix.MAX_SEGMENT
    transport.script = [
        [b"\x15\xea\x05\x00"],
        [b"\x15\xe0\x30\x00\x01"],
        [b"\x15\xe0\x33\x00"],
    ]
    result = await session.upload_gif(gif, speed=45)
    assert result.cached is False
    assert result.digest == digest
    assert result.blob_size == len(blob)
    inners = transport.inner_writes()
    commands = [inner[1:] if inner.startswith(b"\x0a") else inner for inner in inners]
    assert commands[0] == matrix.cache_check_command(digest)
    assert commands[1] == matrix.frame_header_command(len(blob))
    segments = [command for command in commands if command.startswith(b"\xe0\x32")]
    assert len(segments) == (len(blob) + matrix.MAX_SEGMENT - 1) // matrix.MAX_SEGMENT
    chunks = [segment[9:] for segment in segments]
    assert all(len(chunk) <= matrix.MAX_SEGMENT for chunk in chunks)
    assert b"".join(chunks) == blob
    assert [segment[8] for segment in segments] == list(range(len(segments)))
    assert commands[-4:] == [
        b"\xe0\x33",
        b"\xe0\x1e\x00",
        b"\xe0\x1e\x00",
        matrix.speed_command(45),
    ]
    assert sleeps == [0.025] * len(segments) + [0.5, 5.0]
    assert all(len(packet) > 0 for packet in transport.written)


@pytest.mark.asyncio
async def test_missing_end_ack_never_activates_or_partially_succeeds() -> None:
    transport, session, sleeps = await _initialized()
    session.upload_end_timeout = 0.0
    gif = b"GIF89a" + bytes(100)
    transport.script = [
        [b"\x15\xea\x05\x00"],
        [b"\x15\xe0\x30\x00\x01"],
    ]
    with pytest.raises(TimeoutError, match="E0 33"):
        await session.upload_gif(gif, speed=50)
    commands = [inner[1:] for inner in transport.inner_writes()]
    assert not any(command.startswith(b"\xea\x07") for command in commands)
    assert not any(command.startswith(b"\xe0\x1e") for command in commands)
    assert sleeps == [0.025]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [0x02, 0xFF])
async def test_cache_check_rejects_unknown_status_without_upload(status: int) -> None:
    transport, session, _sleeps = await _initialized()
    transport.script = [[bytes([0x15, 0xEA, 0x05, status])]]
    with pytest.raises(matrix.MatrixProtocolError, match="cache"):
        await session.upload_gif(b"GIF89a" + bytes(20), speed=50)
    assert len(transport.inner_writes()) == 1


@pytest.mark.asyncio
async def test_speed_and_clock_validate_without_waiting_for_an_ack() -> None:
    transport, session, _sleeps = await _initialized()
    await session.speed(75)
    await session.clock(4)
    assert transport.inner_writes() == [
        b"\x0a" + matrix.speed_command(75),
        b"\x0a" + matrix.clock_command(4),
    ]


@pytest.mark.asyncio
async def test_large_upload_pauses_each_segment_when_over_threshold() -> None:
    transport, session, sleeps = await _initialized()
    gif = bytes(range(256)) * 18
    digest = matrix.gif_digest(gif)
    meta = matrix.gif_metadata(len(gif), digest)
    segment_count = (len(matrix.content_blob(digest, meta, gif)) + 489) // 490
    assert segment_count > 8
    transport.script = [
        [b"\x15\xea\x05\x00"],
        [b"\x15\xe0\x30\x00\x01"],
        [b"\x15\xe0\x33\x00"],
    ]
    await session.upload_gif(gif, speed=50)
    assert sleeps == [0.025] * segment_count + [0.5, 5.0]


@pytest.mark.asyncio
async def test_positive_response_wait_timeout_is_reported_with_label() -> None:
    _transport, session, _sleeps = await _initialized()

    class TimingOutQueue:
        async def get(self) -> bytes:
            raise TimeoutError

        def get_nowait(self) -> bytes:
            raise asyncio.QueueEmpty

    session._rx = TimingOutQueue()  # type: ignore[assignment]
    with pytest.raises(TimeoutError, match="power status"):
        await session.power(True)


@pytest.mark.asyncio
async def test_cache_miss_consumes_ea24_readiness_before_completion() -> None:
    transport, session, sleeps = await _initialized()
    session.activation_ready_timeout = 1.0
    gif = b"GIF89a" + bytes(100)
    transport.script = [
        [b"\x15\xea\x05\x00"],
        [b"\x15\xe0\x30\x00\x01"],
        None,
        [b"\x15\xe0\x33\x00"],
        None,
        None,
        [b"\x15\xea\x24\x00"],
    ]
    result = await session.upload_gif(gif, speed=50)
    assert result.cached is False
    assert sleeps[-2:] == [0.5, 5.0]
    assert any(inner.startswith(b"\x0a\xea\x07") for inner in transport.inner_writes())


@pytest.mark.asyncio
async def test_low_mtu_capacity_fails_before_any_partial_transfer() -> None:
    transport, session, _sleeps = await _initialized()
    session._max_segment = 1
    transport.script = [[b"\x15\xea\x05\x00"]]
    with pytest.raises(ValueError, match="segments"):
        await session.upload_gif(b"GIF89a" + bytes(300), speed=50)
    commands = [inner[1:] for inner in transport.inner_writes()]
    assert commands == [matrix.cache_check_command(matrix.gif_digest(b"GIF89a" + bytes(300)))]
    assert not any(command.startswith(b"\xe0\x30") for command in commands)


@pytest.mark.asyncio
async def test_stale_queue_items_are_discarded_before_next_command() -> None:
    transport, session, _sleeps = await _initialized()
    session._rx.put_nowait(b"\x15\xea\x24\x00")
    transport.script = [[_status_inner(0x16)]]
    await session.power(True)
    assert session.status is not None and session.status.power is True


def test_upload_result_and_protocol_errors_have_useful_types() -> None:
    result = matrix.UploadResult(cached=True, digest=b"d" * 16, blob_size=12)
    assert isinstance(result, matrix.UploadResult)
    assert issubclass(matrix.MatrixProtocolError, RuntimeError)


def test_decode_frame_reports_upload_v1_length_and_sequence() -> None:
    packet = matrix.MatrixFramer().wrap(b"\x0a" + bytes(500))
    flags, inner = matrix.decode_frame(packet)
    assert flags == 0x01
    assert inner == b"\x0a" + bytes(500)
