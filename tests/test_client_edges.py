"""Guard clauses and less common codec branches of LightClient."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest
from test_client import (
    FakeBleakClient,
    FakeCharacteristic,
    FakeDevice,
    FakeService,
)

from custom_components.surplife_ble.core import curtain_c2
from custom_components.surplife_ble.core.animations import AnimationCommand
from custom_components.surplife_ble.core.client import LightClient
from custom_components.surplife_ble.core.models import (
    LightState,
    ProtocolResolution,
    StripProfile,
    TrafficRecord,
)
from custom_components.surplife_ble.core.protocol import CURTAIN_C2_CODEC, ProbeFrame

PROBE = ProbeFrame("query", b"\x81\x8a\x8b", "raw")


def _client(fake: Any | None = None) -> LightClient:
    fake = fake or FakeBleakClient()
    return LightClient(FakeDevice(), client_factory=lambda _device: fake)  # type: ignore[arg-type]


def _resolved(codec: str, *, capabilities: set[str] | None = None) -> LightClient:
    """A client with a resolved codec whose writes are recorded, not sent."""
    client = _client()
    client.resolution = ProtocolResolution(
        frame_family="test",
        codec=codec,
        confidence=1.0,
        repeatable=True,
        capabilities=capabilities or set(),
    )
    client._probe_frame = PROBE
    client._send_inner = AsyncMock()  # type: ignore[method-assign]
    return client


def _sent(client: LightClient) -> list[bytes]:
    return [call.args[0] for call in client._send_inner.await_args_list]  # type: ignore[attr-defined]


class _NoFf02Client(FakeBleakClient):
    """A device whose only notify characteristic is not FF02, and has no FF01."""

    def __init__(self) -> None:
        super().__init__()
        self.notify = FakeCharacteristic(
            "0000ff03-0000-1000-8000-00805f9b34fb", 0x14, ["read", "notify"]
        )
        self.services = [FakeService("0000ffff-0000-1000-8000-00805f9b34fb", 1, [self.notify])]


@pytest.mark.asyncio
async def test_connection_guards() -> None:
    client = _client()
    await client.clear_cache()  # no client yet
    await client.disconnect()  # nothing to disconnect
    with pytest.raises(ConnectionError):
        client._require_client()
    profile = await client.inspect_gatt()  # connects on demand
    assert profile.writable
    await client.connect()  # already connected
    client.mark_disconnected(object())  # a stale client's callback is ignored
    await client.disconnect()


@pytest.mark.asyncio
async def test_clear_cache_handles_sync_async_and_failing_caches() -> None:
    fake = FakeBleakClient()
    client = _client(fake)
    await client.connect()
    calls: list[str] = []
    fake.clear_cache = lambda: calls.append("sync")  # type: ignore[attr-defined]
    await client.clear_cache()

    async def async_clear() -> None:
        calls.append("async")

    fake.clear_cache = async_clear  # type: ignore[attr-defined]
    await client.clear_cache()

    def broken() -> None:
        raise OSError("bluez")

    fake.clear_cache = broken  # type: ignore[attr-defined]
    await client.clear_cache()
    assert calls == ["sync", "async"]


@pytest.mark.asyncio
async def test_a_device_without_ff01_or_ff02_is_refused() -> None:
    client = _client(_NoFf02Client())
    with pytest.raises(RuntimeError, match="FF02"):
        await client.subscribe_ff02()
    with pytest.raises(RuntimeError, match="FF01"):
        await client.send_frames([b"\x01"], note="test")
    with pytest.raises(RuntimeError, match="writable"):
        await client._write(b"\x01")


class _ReadOnlyStateClient(FakeBleakClient):
    """Answers no notifications; its state is only readable, and one write fails."""

    def __init__(self) -> None:
        super().__init__()
        self.extra = FakeCharacteristic(
            "0000ff05-0000-1000-8000-00805f9b34fb", 0x20, ["write"]
        )
        self.services[0].characteristics.insert(0, self.extra)

    async def write_gatt_char(self, uuid: str, data: bytes, response: bool | None = None) -> None:
        if uuid == self.write.uuid:
            raise OSError("write refused")
        self.writes.append((uuid, bytes(data), response))

    async def read_gatt_char(self, uuid: str) -> bytearray:
        return bytearray(self.state) if uuid == self.notify.uuid else bytearray()


@pytest.mark.asyncio
async def test_exhaustive_probe_reads_state_and_survives_a_failed_write() -> None:
    client = _client(_ReadOnlyStateClient())
    notes: list[str] = []
    def note(record: Any) -> None:
        notes.append(str(getattr(record, "note", None) or record.get("note", "")))

    client.capture.write = note  # type: ignore[method-assign,union-attr]
    resolution = await client.probe(allow_writes=True, response_timeout=0.01, exhaustive=True)
    assert resolution is not None
    assert any("probe write failed" in note for note in notes)


class _AnswersOnceClient(FakeBleakClient):
    def __init__(self) -> None:
        super().__init__()
        self.answers = 1

    async def write_gatt_char(self, uuid: str, data: bytes, response: bool | None = None) -> None:
        self.writes.append((uuid, bytes(data), response))
        if bytes(data) == bytes.fromhex("818a8b96") and self.answers:
            self.answers -= 1
            self.callbacks[self.notify.uuid](self.notify, bytearray(self.state))


@pytest.mark.asyncio
async def test_a_single_unconfirmed_answer_is_kept_as_the_best_guess() -> None:
    client = _client(_AnswersOnceClient())
    resolution = await client.probe(allow_writes=True, response_timeout=0.01)
    assert resolution is not None
    assert any("not confirmed" in note for note in resolution.notes)


@pytest.mark.asyncio
async def test_query_state_probes_first_and_raw_state_returns_bytes() -> None:
    fake = FakeBleakClient()
    client = _client(fake)
    assert await client.query_state(response_timeout=0.01) is not None  # connects and probes
    raw = await client.query_raw_state()
    assert raw == fake.state
    client.query_state = AsyncMock(return_value=None)  # type: ignore[method-assign]
    assert await client.query_raw_state() is None


def test_pushed_state_needs_a_repeatable_resolution_and_a_state() -> None:
    client = _client()
    assert client.accept_pushed_state(b"\x00") is None
    client.resolution = ProtocolResolution("extended-ea81", CURTAIN_C2_CODEC, 1.0, repeatable=True)
    state = bytes.fromhex("ea810100c20323620164f00000000000010190000001020300")
    from unittest.mock import patch

    with patch(
        "custom_components.surplife_ble.core.client.parse_state", return_value=None
    ):
        assert client.accept_pushed_state(state) is None


@pytest.mark.asyncio
async def test_control_needs_a_repeatable_resolution() -> None:
    client = _client()
    with pytest.raises(RuntimeError, match="repeatable"):
        await client.set_power(True)
    client.resolution = ProtocolResolution("extended-ea81", CURTAIN_C2_CODEC, 1.0)
    with pytest.raises(RuntimeError, match="repeatable"):
        client._require_curtain()


@pytest.mark.asyncio
async def test_power_for_classic_original_and_extended_codecs() -> None:
    classic = _resolved("classic-8byte")
    await classic.set_power(True)
    assert _sent(classic)[0][0] == 0x71
    assert classic.state is not None and classic.state.assumed

    original = _resolved("original-ledenet")
    await original.set_power(False)
    assert _sent(original)[0][0] == 0xCC

    extended = _resolved("extended-custom")
    extended.state = LightState(brightness=128)
    await extended.set_power(True)
    await extended.set_power(False)
    assert [p[3] for p in _sent(extended)[1:]] == [0x24, 0x23]


def test_mark_power_creates_a_state() -> None:
    client = _client()
    client._mark_power(False)
    assert client.state is not None
    assert client.state.power is False
    assert client.state.assumed


@pytest.mark.asyncio
async def test_symphony_only_commands_refuse_other_codecs() -> None:
    client = _resolved("classic-8byte")
    assert await client.query_strip_profile() is None
    with pytest.raises(RuntimeError, match="symphony"):
        await client.set_segments([(1, 2, 3)])
    with pytest.raises(RuntimeError, match="symphony"):
        await client.set_animation(AnimationCommand(model=1, colors=((255, 0, 0),)))
    with pytest.raises(RuntimeError, match="pixels need"):
        client._require_symphony("pixels")
    iotbt = _resolved("iotbt-ea81")
    with pytest.raises(ValueError):
        await iotbt.set_segments([])


@pytest.mark.asyncio
async def test_strip_profile_query_logs_an_unparsed_reply() -> None:
    client = _resolved("iotbt-ea81")
    client._notifications.put_nowait(("ff02", b"\x01\x02\x03"))

    async def send(*_args: Any, **_kwargs: Any) -> None:
        return None

    client._flush_notifications = lambda: None  # type: ignore[method-assign]
    client._send_inner = send  # type: ignore[method-assign]
    assert await client.query_strip_profile(response_timeout=0.01) is None


def test_point_count_follows_the_strip_profile() -> None:
    client = _client()
    client.strip_profile = StripProfile(300, 6, 1, 2, 0, 0)
    assert client.point_count == 255


@pytest.mark.asyncio
async def test_animation_logs_a_different_reported_model() -> None:
    client = _resolved("iotbt-ea81")
    client.query_state = AsyncMock(  # type: ignore[method-assign]
        return_value=LightState(power=True, animation_model=9, raw_hex="00")
    )
    await client.set_animation(AnimationCommand(model=1, colors=((255, 0, 0),)))
    assert client.state is not None
    assert client.state.animation_model == 1


@pytest.mark.asyncio
async def test_extended_color_and_white_including_the_e122_candidate() -> None:
    client = _resolved("extended-custom", capabilities={"candidate-e122"})
    await client.set_rgb(255, 0, 0, experimental_e122=True)
    await client.set_rgb(255, 0, 0)
    await client.set_white(50, experimental_e122=True)
    await client.set_white(50)
    sent = _sent(client)
    assert sent[0][:2] == b"\xe1\x22"
    assert sent[2][:2] == b"\xe1\x22"

    locked = _resolved("extended-custom")
    with pytest.raises(RuntimeError, match="E1 22"):
        await locked.set_rgb(1, 2, 3, experimental_e122=True)
    with pytest.raises(RuntimeError, match="E1 22"):
        await locked.set_white(10, experimental_e122=True)

    classic = _resolved("classic-9byte")
    await classic.set_white(50)
    assert len(_sent(classic)[0]) == 9


@pytest.mark.asyncio
async def test_brightness_resends_white_or_color_on_other_codecs() -> None:
    client = _resolved("extended-custom")
    client.state = LightState(white=200)
    await client.set_brightness(40)
    client.state = LightState(rgb=(0, 0, 255), white=0)
    await client.set_brightness(40)
    client.state = None
    await client.set_brightness(40)
    assert len(_sent(client)) == 3


@pytest.mark.asyncio
async def test_raw_write_and_replay_guards() -> None:
    fake = FakeBleakClient()
    client = _client(fake)
    with pytest.raises(ValueError, match="1 to 512"):
        await client.raw_write(fake.write.uuid, b"", allow_raw_write=True)
    with pytest.raises(PermissionError):
        await client.replay([], allow_raw_write=False)
    with pytest.raises(ValueError, match="negative"):
        await client.replay([], allow_raw_write=True, delay=-1)
    record = TrafficRecord(
        device_id="x", direction="tx", payload_hex="01", characteristic=fake.write.uuid
    )
    await client.replay([record, record], allow_raw_write=True, delay=0.001)
    assert [w[1] for w in fake.writes] == [b"\x01", b"\x01"]


@pytest.mark.asyncio
async def test_curtain_brightness_replays_a_diy_animation_with_the_default_mode() -> None:
    client = _resolved(CURTAIN_C2_CODEC)
    client.state = LightState(mode=curtain_c2.MODE_DIY, play_mode=None, speed=None)
    client.play_animation = AsyncMock()  # type: ignore[method-assign]
    await client.set_brightness(30)
    client.play_animation.assert_awaited_once_with(curtain_c2.DEFAULT_PLAY_MODE, 50, 30)


@pytest.mark.asyncio
async def test_unacked_upload_steps_drain_replies() -> None:
    client = _resolved(CURTAIN_C2_CODEC)
    client._ensure_ff02 = AsyncMock()  # type: ignore[method-assign]
    client.send_frames = AsyncMock()  # type: ignore[method-assign]
    replies = iter([b"\xea\x01\x00", b"\x00\x00\x00", None])
    client.wait_notification = AsyncMock(side_effect=lambda _s: next(replies))  # type: ignore[method-assign]
    lines: list[str] = []
    await client.upload_steps(
        [curtain_c2.UploadStep("begin", b"\xea\x01" + bytes(20), False)], progress=lines.append
    )
    assert any("reply: EA 01" in line for line in lines)
