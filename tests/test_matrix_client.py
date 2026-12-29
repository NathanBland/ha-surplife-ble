"""Tests for MatrixClient over a deterministic fake Bleak transport."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

import pytest

from custom_components.surplife_ble.core import matrix_protocol as matrix
from custom_components.surplife_ble.core.matrix_client import MatrixClient

ADDRESS = "AA:BB:CC:DD:EE:FF"


def _status(
    prefix: int = 0x16,
    power: int = 0x23,
    brightness: int = 80,
    *,
    product: int = 0x0205,
    width: int = 32,
    height: int = 16,
) -> bytes:
    return bytes(
        [
            prefix,
            0xEA,
            0x81,
            0x00,
            product >> 8,
            product & 0xFF,
            0x06,
            power,
            0x00,
            0x00,
            0x32,
            0x00,
            0x00,
            0x00,
            brightness,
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


class FakeBleak:
    def __init__(
        self,
        *,
        respond: bool = True,
        cached: bool = True,
        product: int = 0x0205,
        width: int = 32,
        height: int = 16,
    ) -> None:
        self.is_connected = False
        self.respond = respond
        self.cached = cached
        self.product = product
        self.width = width
        self.height = height
        self.callbacks: dict[str, Any] = {}
        self.writes: list[tuple[str, bytes, bool | None]] = []
        self.active_writes = 0
        self.max_active_writes = 0
        self.cache_cleared = False
        self._framer = matrix.MatrixFramer()
        self._power = 0x23
        self._brightness = 80

    async def connect(self) -> bool:
        self.is_connected = True
        return True

    async def disconnect(self) -> bool:
        self.is_connected = False
        return True

    async def start_notify(self, uuid: str, callback: Any) -> None:
        self.callbacks[uuid] = callback

    async def stop_notify(self, uuid: str) -> None:
        self.callbacks.pop(uuid, None)

    def clear_cache(self) -> None:
        self.cache_cleared = True

    def _notify(self, inner: bytes) -> None:
        raw = self._framer.wrap(inner)
        self.callbacks[matrix.NOTIFY_UUID](None, bytearray(raw))

    async def write_gatt_char(self, uuid: str, data: bytes, response: bool | None = None) -> None:
        self.writes.append((uuid, bytes(data), response))
        self.active_writes += 1
        self.max_active_writes = max(self.max_active_writes, self.active_writes)
        try:
            await asyncio.sleep(0)
            _flags, inner = matrix.decode_frame(bytes(data))
            if not self.respond:
                return
            if inner == b"\x0a\xea\x81\x8a\x8b\x59":
                self._notify(
                    _status(
                        0x15,
                        product=self.product,
                        width=self.width,
                        height=self.height,
                    )
                )
                self._notify(
                    _status(
                        0x16,
                        product=self.product,
                        width=self.width,
                        height=self.height,
                    )
                )
                return
            if not inner.startswith(b"\x0a"):
                return
            command = inner[1:]
            if command.startswith(b"\xe0\x01\x00") and len(command) >= 5:
                if command[3] in (0x23, 0x24):
                    self._power = command[3]
                    self._notify(
                        _status(
                            0x16,
                            power=self._power,
                            brightness=self._brightness,
                            product=self.product,
                            width=self.width,
                            height=self.height,
                        )
                    )
                elif command[3] == 0x01:
                    self._brightness = command[6]
                    self._notify(
                        _status(
                            0x16,
                            power=self._power,
                            brightness=self._brightness,
                            product=self.product,
                            width=self.width,
                            height=self.height,
                        )
                    )
            elif command.startswith(b"\xea\x05\x01"):
                self._notify(b"\x15\xea\x05" + (b"\x01" if self.cached else b"\x00"))
            elif command.startswith(b"\xe0\x30"):
                self._notify(b"\x15\xe0\x30\x00\x01")
            elif command == b"\xe0\x33":
                self._notify(b"\x15\xe0\x33\x00")
            elif command.startswith(b"\xea\x07"):
                self._notify(b"\x15\xea\x24\x00")
        finally:
            self.active_writes -= 1


async def _no_sleep(_delay: float) -> None:
    return None


@pytest.mark.asyncio
async def test_transport_only_requires_gatt_response_for_large_segments() -> None:
    from custom_components.surplife_ble.core.matrix_client import MatrixTransport

    fake = FakeBleak()
    transport = MatrixTransport(fake)  # type: ignore[arg-type]
    framer = matrix.MatrixFramer()
    boundary_small = framer.wrap(bytes(56))
    assert len(boundary_small) == 64
    await transport.write(boundary_small)
    assert fake.writes[-1][2] is False
    boundary_large = framer.wrap(bytes(57))
    assert len(boundary_large) == 65
    await transport.write(boundary_large)
    assert fake.writes[-1][2] is True


@pytest.mark.asyncio
async def test_connect_rejects_mtu_too_small_for_cache_check() -> None:
    fake = FakeBleak()
    fake.mtu_size = 30  # type: ignore[attr-defined]
    client = _client(fake)
    with pytest.raises(RuntimeError, match="ATT MTU 30"):
        await client.connect()
    assert not fake.is_connected
    assert client._client is None


@pytest.mark.asyncio
async def test_segmented_cache_miss_upload_respects_mtu_and_uses_confirmed_writes() -> None:
    fake = FakeBleak(cached=False)
    fake.mtu_size = 247  # type: ignore[attr-defined]
    client = _client(fake)
    await client.connect()
    gif = b"GIF89a" + bytes(range(256)) * 2
    result = await client.upload_gif(gif, speed=50)
    assert result.cached is False
    segments = [
        item for item in fake.writes if matrix.decode_frame(item[1])[1].startswith(b"\x0a\xe0\x32")
    ]
    assert len(segments) >= 2
    assert any(item[2] is True for item in segments)
    for item in segments:
        packet = item[1]
        assert item[2] is (len(packet) > 64)
        inner = matrix.decode_frame(packet)[1]
        chunk = inner[10:]
        assert 1 <= len(chunk) <= 226
    assert any(matrix.decode_frame(item[1])[1].startswith(b"\x0a\xea\x07") for item in fake.writes)


def _client(fake: FakeBleak, **kwargs: Any) -> MatrixClient:
    return MatrixClient(
        object(),  # type: ignore[arg-type]
        width=32,
        height=16,
        client_factory=lambda _device: fake,
        clock=lambda: datetime(2026, 12, 28, 13, 14, 15),
        sleep=_no_sleep,
        **kwargs,
    )


@pytest.mark.asyncio
async def test_connect_handshake_and_query_state_do_not_poll_or_reconnect() -> None:
    fake = FakeBleak()
    calls = 0

    def factory(_device: object) -> FakeBleak:
        nonlocal calls
        calls += 1
        return fake

    client = MatrixClient(
        object(),  # type: ignore[arg-type]
        width=32,
        height=16,
        client_factory=factory,
        clock=lambda: datetime(2026, 12, 28, 13, 14, 15),
        sleep=_no_sleep,
    )
    await client.connect()
    assert calls == 1
    assert len(fake.writes) == 3
    assert client.resolved
    assert client.grid_size == (32, 16)
    assert client.state is not None
    assert client.state.power is True
    assert client.state.brightness == round(80 * 255 / 100)
    assert client.resolution is not None
    assert client.resolution.codec == "iotbt-ea81-matrix"
    assert client.resolution.product_id == 0x0205
    for _ in range(5):
        state = await client.query_state()
        assert state is not None and state.power is True
    assert calls == 1
    assert len(fake.writes) == 3
    await client.connect()
    assert calls == 1 and len(fake.writes) == 3


@pytest.mark.asyncio
async def test_commands_share_one_session_and_serialize_the_whole_exchange() -> None:
    fake = FakeBleak()
    client = _client(fake)
    await client.connect()
    before = len(fake.writes)
    await asyncio.gather(client.set_power(False), client.set_brightness(99))
    assert fake.max_active_writes == 1
    assert client.state is not None
    assert client.state.power is False
    assert client.state.brightness == round(99 * 255 / 100)
    await client.set_power(True)
    await client.set_brightness(42)
    await client.set_speed(70)
    await client.set_clock(3)
    assert client.state.speed == 70
    assert len(fake.writes) == before + 6
    assert client.connected


@pytest.mark.asyncio
async def test_upload_and_cache_result_update_speed_without_reconnecting() -> None:
    fake = FakeBleak(cached=True)
    client = _client(fake)
    await client.connect()
    count = len(fake.writes)
    result = await client.upload_gif(b"GIF89a" + bytes(30), speed=60)
    assert result.cached is True
    assert client.state is not None and client.state.speed == 60
    assert len(fake.writes) == count + 2


@pytest.mark.asyncio
async def test_upload_gif_defaults_to_speed_100() -> None:
    fake = FakeBleak(cached=True)
    client = _client(fake)
    await client.connect()
    await client.upload_gif(b"GIF89a" + bytes(30))
    speed_packets = [
        matrix.decode_frame(packet[1])[1]
        for packet in fake.writes
        if matrix.decode_frame(packet[1])[1].startswith(b"\x0a\xea\x07")
    ]
    assert speed_packets
    assert speed_packets[-1] == b"\x0a" + matrix.speed_command(100)
    assert client.state is not None and client.state.speed == 100


@pytest.mark.asyncio
async def test_unexpected_disconnect_notifies_once_and_intentional_disconnect_does_not() -> None:
    fake = FakeBleak()
    events: list[str] = []
    client = _client(
        fake,
        disconnected_listener=lambda: events.append("down"),
        connected_listener=lambda: events.append("up"),
    )
    await client.connect()
    assert events == ["up"]
    client.mark_disconnected(fake)
    client.mark_disconnected(fake)
    assert events == ["up", "down"]
    assert not client.resolved
    with pytest.raises(ConnectionError):
        await client.set_power(True)

    fake = FakeBleak()
    client = _client(fake, disconnected_listener=lambda: events.append("bad"))
    await client.connect()
    client.set_ble_device(object(), None)  # type: ignore[arg-type]
    await client.disconnect()
    client.mark_disconnected(fake)
    assert events == ["up", "down"]
    assert client._client is None
    assert fake.cache_cleared is True


@pytest.mark.asyncio
async def test_failed_handshake_disconnects_and_clears_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeBleak(respond=False)
    client = MatrixClient(
        object(),  # type: ignore[arg-type]
        width=32,
        height=16,
        client_factory=lambda _device: fake,
        clock=lambda: datetime(2026, 12, 28, 13, 14, 15),
        sleep=_no_sleep,
    )

    class FailingSession(matrix.MatrixSession):
        async def initialize(self, now: datetime) -> matrix.MatrixStatus:
            raise TimeoutError("handshake timeout")

    monkeypatch.setattr(
        "custom_components.surplife_ble.core.matrix_client.MatrixSession",
        FailingSession,
    )
    with pytest.raises(TimeoutError, match="handshake"):
        await client.connect()
    assert client._client is None
    assert not fake.is_connected
    assert fake.cache_cleared is True
    assert not client.connected


@pytest.mark.asyncio
async def test_cache_clear_failures_do_not_block_disconnect_or_failed_connect(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="custom_components.surplife_ble.core.matrix_client")

    async def failing_clear() -> None:
        raise RuntimeError("cache clear failed")

    fake = FakeBleak()
    fake.clear_cache = failing_clear  # type: ignore[method-assign]
    client = _client(fake)
    await client.connect()
    await client.disconnect()
    assert client._client is None
    assert not fake.is_connected

    broken = FakeBleak(respond=False)
    broken.clear_cache = failing_clear  # type: ignore[method-assign]
    broken_client = _client(broken)

    class FailingSession(matrix.MatrixSession):
        async def initialize(self, now: datetime) -> matrix.MatrixStatus:
            raise TimeoutError("handshake timeout")

    monkeypatch.setattr(
        "custom_components.surplife_ble.core.matrix_client.MatrixSession",
        FailingSession,
    )
    with pytest.raises(TimeoutError, match="handshake"):
        await broken_client.connect()
    assert broken_client._client is None
    assert not broken.is_connected
    assert "cache clear failed" in caplog.text


@pytest.mark.asyncio
async def test_clear_cache_skips_legacy_bleak_wrapper() -> None:
    from bleak import BleakClient

    class LegacyClient(BleakClient):
        called = False

        async def clear_cache(self) -> bool:
            type(self).called = True
            return True

    legacy = object.__new__(LegacyClient)
    await MatrixClient._clear_client_cache(legacy)  # type: ignore[arg-type]
    assert LegacyClient.called is False


@pytest.mark.asyncio
async def test_mtu_acquire_malformed_notification_and_async_cache_clear() -> None:
    fake = FakeBleak()
    backend = type("Backend", (), {"called": False})()

    async def acquire_mtu() -> None:
        backend.called = True

    backend._acquire_mtu = acquire_mtu  # type: ignore[attr-defined]
    fake._backend = backend  # type: ignore[attr-defined]
    cleared = False

    async def clear_cache() -> None:
        nonlocal cleared
        cleared = True

    fake.clear_cache = clear_cache  # type: ignore[method-assign]
    client = _client(fake)
    assert client.grid_size == (32, 16)
    await client.disconnect()
    assert client._client is None
    assert cleared is False
    await client.connect()
    assert backend.called
    fake.callbacks[matrix.NOTIFY_UUID](None, bytearray(b"\x02\x01\x80\x00\x00\x00\x00\x01"))
    assert client.resolved
    await client.disconnect()
    assert cleared


@pytest.mark.asyncio
async def test_default_factory_uses_bleak_retry_connector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeBleak()
    calls: list[dict[str, Any]] = []

    async def establish(*args: Any, **kwargs: Any) -> FakeBleak:
        calls.append({"args": args, "kwargs": kwargs})
        return fake

    monkeypatch.setattr("bleak_retry_connector.establish_connection", establish)
    device = type("Device", (), {"address": ADDRESS})()
    client = MatrixClient(
        device,  # type: ignore[arg-type]
        width=32,
        height=16,
        clock=lambda: datetime(2026, 12, 28, 13, 14, 15),
        sleep=_no_sleep,
    )
    await client.connect()
    assert len(calls) == 1
    assert calls[0]["kwargs"]["max_attempts"] == 1
    assert calls[0]["kwargs"]["use_services_cache"] is True
    disconnected_callback = calls[0]["args"][3]
    disconnected_callback(fake)
    assert not client.resolved
