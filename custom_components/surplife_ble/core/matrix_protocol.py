"""Home-Assistant-independent protocol and upload state machine for Matrix panels.

The framing, initialization, status layout, and upload flow follow
dsalaj/surplife-matrix-ble (MIT, Copyright (c) 2026 Darjan Salaj) and the
protocol notes from lambdafu/surplife (MIT, Copyright (c) 2026 Marcus Brinkmann).
See NOTICE.md for the full attribution.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

WRITE_UUID = "0000ff01-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000ff02-0000-1000-8000-00805f9b34fb"

MATRIX_PRODUCT_IDS = frozenset({0x0205, 0x00DD})
MAX_SEGMENT = 490
SEGMENT_PAUSE_SECONDS = 0.025
UPLOAD_SETTLE_SECONDS = 0.5
ACTIVATION_READY_TIMEOUT_SECONDS = 3.0
ACTIVATION_SETTLE_SECONDS = 5.0

_LOGGER = logging.getLogger(__name__)


class MatrixProtocolError(RuntimeError):
    """A Matrix response or frame violates the known wire format."""


class MatrixTransport(Protocol):
    """The only transport operation the state machine needs."""

    async def write(self, packet: bytes) -> None: ...


@dataclass(frozen=True, slots=True)
class MatrixStatus:
    """State reported by one or two EA 81 notifications."""

    power: bool
    brightness: int
    speed: int
    width: int
    height: int
    product_id: int


@dataclass(frozen=True, slots=True)
class UploadResult:
    """Outcome of one GIF upload or cache activation."""

    cached: bool
    digest: bytes
    blob_size: int


@dataclass(slots=True)
class MatrixFramer:
    """Wrap inner payloads with a 16-bit sequence starting at 0x0100."""

    sequence: int = 0x0100
    length_mode: str = "be16"

    def wrap(self, inner: bytes, *, length_mode: str | None = None) -> bytes:
        """Frame one payload in the panel's 16-bit sequence or legacy u8 layout."""
        data = bytes(inner)
        if not data:
            raise ValueError("an inner packet must contain at least one byte")
        mode = self.length_mode if length_mode is None else length_mode
        if mode not in ("be16", "u8"):
            raise ValueError(f"unsupported length mode: {mode}")
        if len(data) > 0xFFFF:
            raise ValueError("inner packet is too long for the framing")
        if mode == "u8" and len(data) > 0xFF:
            raise ValueError("u8 framing cannot encode more than 255 bytes")
        self.sequence = (self.sequence + 1) & 0xFFFF
        length = (len(data) - 1).to_bytes(2, "big")
        if mode == "be16":
            return (
                self.sequence.to_bytes(2, "big")
                + b"\x80\x00"
                + length
                + len(data).to_bytes(2, "big")
                + data
            )
        return (
            b"\x00"
            + bytes((self.sequence & 0xFF,))
            + b"\x80\x00"
            + length
            + bytes((len(data),))
            + data
        )


def decode_frame(raw: bytes) -> tuple[int, bytes]:
    """Validate and decode one complete frame, returning its type byte and inner."""
    data = bytes(raw)
    if len(data) < 7:
        raise MatrixProtocolError("frame is too short")
    flags = data[0]
    if flags not in (0x00, 0x01, 0x05):
        raise MatrixProtocolError(f"unsupported frame flags {flags:#04x}")
    if data[2:4] != b"\x80\x00":
        raise MatrixProtocolError("frame marker 80 00 is missing")
    declared = int.from_bytes(data[4:6], "big") + 1
    if flags & 0x01:
        if len(data) < 8:
            raise MatrixProtocolError("v1 frame is shorter than its header")
        header_length = 8
        encoded_length = int.from_bytes(data[6:8], "big")
    else:
        header_length = 7
        encoded_length = data[6]
    if declared != encoded_length:
        raise MatrixProtocolError("the two frame length fields disagree")
    if len(data) != header_length + declared:
        raise MatrixProtocolError("frame length does not match its payload")
    return flags, data[header_length:]


class MatrixNotificationDecoder:
    """Incrementally reassemble one or more frames from BLE notifications."""

    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, chunk: bytes) -> list[bytes]:
        """Append one notification and return every complete inner payload."""
        self._buffer.extend(chunk)
        if len(self._buffer) > 0xFFFF + 8:
            self._buffer.clear()
            raise MatrixProtocolError("pending notification buffer is too large")
        complete: list[bytes] = []
        while len(self._buffer) >= 7:
            flags = self._buffer[0]
            if flags not in (0x00, 0x01, 0x05):
                self._buffer.clear()
                raise MatrixProtocolError(f"unsupported frame flags {flags:#04x}")
            if self._buffer[2:4] != b"\x80\x00":
                self._buffer.clear()
                raise MatrixProtocolError("frame marker 80 00 is missing")
            header_length = 8 if flags & 0x01 else 7
            if len(self._buffer) < header_length:
                break
            declared = int.from_bytes(self._buffer[4:6], "big") + 1
            encoded_length = (
                int.from_bytes(self._buffer[6:8], "big") if flags & 0x01 else self._buffer[6]
            )
            if declared != encoded_length:
                self._buffer.clear()
                raise MatrixProtocolError("the two frame length fields disagree")
            total = header_length + declared
            if len(self._buffer) < total:
                break
            frame = bytes(self._buffer[:total])
            del self._buffer[:total]
            complete.append(decode_frame(frame)[1])
        return complete


def time_sync_command(now: datetime) -> bytes:
    """Build 10 14 with local date, time, weekday, fixed tail, and checksum."""
    command = bytes(
        (
            0x10,
            0x14,
            now.year - 2000,
            now.month,
            now.day,
            now.hour,
            now.minute,
            now.second,
            now.isoweekday(),
            0x00,
            0x0F,
        )
    )
    return command + bytes((sum(command) & 0xFF,))


def _percent(value: int, *, minimum: int = 0) -> int:
    if not minimum <= value <= 100:
        raise ValueError(f"value must be between {minimum} and 100")
    return value


def power_command(on: bool) -> bytes:
    """Build E0 01 power with subcommand 23 (on) or 24 (off)."""
    return bytes((0xE0, 0x01, 0x00, 0x23 if on else 0x24)) + bytes(10)


def brightness_command(value: int) -> bytes:
    """Build E0 01 brightness, repeated in both value lanes."""
    level = _percent(value)
    return bytes((0xE0, 0x01, 0x00, 0x01, 0x00, 0x00, level, 0x00, level)) + bytes(5)


def speed_command(value: int) -> bytes:
    """Build EA 07 GIF speed (1 slow to 100 fast)."""
    return bytes((0xEA, 0x07, 0x00, _percent(value, minimum=1)))


def clock_command(style: int) -> bytes:
    """Build EA 10 for clock styles 0-7 in 24-hour mode without date."""
    if not 0 <= style <= 7:
        raise ValueError("clock style must be between 0 and 7")
    return bytes((0xEA, 0x10, style, 0x02, 0x00))


def gif_digest(gif: bytes) -> bytes:
    """Return the 16-byte MD5 cache key used for GIF type b."""
    return hashlib.md5(b"b" + gif, usedforsecurity=False).digest()


def gif_metadata(length: int, digest: bytes) -> bytes:
    """Return deterministic JSON metadata for a raw GIF upload."""
    if len(digest) != 16:
        raise ValueError("digest must contain 16 bytes")
    document = {
        "v": 1,
        "mant_type": 0,
        "enable_a2pl": 1,
        "layers": [
            {
                "nm": str(uuid.UUID(bytes=digest)),
                "type": "b",
                "amt_pos": 0,
                "frame_num": 0,
                "amt_length": length,
                "amt_fmt": 2,
            }
        ],
        "all_file_type": "b",
    }
    return json.dumps(document, separators=(",", ":")).encode()


def content_blob(digest: bytes, metadata: bytes, payload: bytes) -> bytes:
    """Build the blob reassembled by the device from E0 32 segments."""
    if len(digest) != 16:
        raise ValueError("digest must contain 16 bytes")
    if len(metadata) > 0xFFFF:
        raise ValueError("metadata is too long")
    return b"\xea\x23\x01\x03" + digest + len(metadata).to_bytes(2, "big") + metadata + payload


def cache_check_command(digest: bytes) -> bytes:
    """Build EA 05 cache check for content type b."""
    if len(digest) != 16:
        raise ValueError("digest must contain 16 bytes")
    return b"\xea\x05\x01" + digest


def frame_header_command(total_size: int) -> bytes:
    """Build E0 30 with the total blob size and the EA 23 trailer."""
    if not 1 <= total_size <= 0xFFFFFFFF:
        raise ValueError("total size is outside the 32-bit range")
    return b"\xe0\x30" + total_size.to_bytes(4, "big") + b"\xea\x23"


def segment_command(index: int, chunk: bytes) -> bytes:
    """Build one E0 32 segment with a 0-based index and at most 490 bytes."""
    if not 0 <= index <= 255:
        raise ValueError("segment index must be between 0 and 255")
    data = bytes(chunk)
    if not 1 <= len(data) <= MAX_SEGMENT:
        raise ValueError(f"segment must contain 1 to {MAX_SEGMENT} bytes")
    return b"\xe0\x32" + len(data).to_bytes(2, "big") + bytes(4) + bytes((index,)) + data


def parse_status(inner: bytes) -> MatrixStatus:
    """Parse a full inner EA 81 notification, including the 15/16 prefix."""
    data = bytes(inner)
    if len(data) < 19:
        raise MatrixProtocolError("EA 81 status is too short")
    if data[0] not in (0x15, 0x16) or data[1:3] != b"\xea\x81":
        raise MatrixProtocolError("not an EA 81 status notification")
    if data[7] not in (0x23, 0x24):
        raise MatrixProtocolError(f"unknown power byte {data[7]:#04x}")
    if data[10] > 100 or data[14] > 100:
        raise MatrixProtocolError("speed or brightness is outside 0-100")
    width = data[17]
    height = data[18]
    if width == 0 or height == 0:
        raise MatrixProtocolError("panel dimensions must be non-zero")
    return MatrixStatus(
        power=data[7] == 0x23,
        brightness=data[14],
        speed=data[10],
        width=width,
        height=height,
        product_id=int.from_bytes(data[4:6], "big"),
    )


def is_matrix_status(status: MatrixStatus) -> bool:
    """Recognize known Matrix signatures without claiming arbitrary EA 81 devices."""
    if status.product_id in MATRIX_PRODUCT_IDS:
        return True
    # The documented 96x16 sibling reports product 00 00 and is distinguishable
    # from other layouts by its exact geometry.
    return status.product_id == 0 and (status.width, status.height) == (96, 16)


def _is_ea81(inner: bytes) -> bool:
    return len(inner) >= 3 and inner[0] in (0x15, 0x16) and inner[1:3] == b"\xea\x81"


def _status_ack(inner: bytes) -> bool:
    return len(inner) >= 3 and inner[0] == 0x16 and inner[1:3] == b"\xea\x81"


def _prefix(*prefix: int) -> Callable[[bytes], bool]:
    expected = bytes(prefix)

    def matches(inner: bytes) -> bool:
        return inner.startswith(expected)

    return matches


class MatrixSession:
    """Serialize Matrix commands and bounded response waits over one transport."""

    def __init__(
        self,
        transport: MatrixTransport,
        *,
        length_mode: str = "be16",
        response_timeout: float = 5.0,
        init_second_timeout: float = 3.0,
        upload_end_timeout: float = 10.0,
        activation_ready_timeout: float = ACTIVATION_READY_TIMEOUT_SECONDS,
        max_segment: int = MAX_SEGMENT,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        if not 1 <= max_segment <= MAX_SEGMENT:
            raise ValueError(f"max_segment must be between 1 and {MAX_SEGMENT}")
        self._max_segment = max_segment
        self._transport = transport
        self._framer = MatrixFramer(length_mode=length_mode)
        self._decoder = MatrixNotificationDecoder()
        self._rx: asyncio.Queue[bytes] = asyncio.Queue(maxsize=256)
        self._lock = asyncio.Lock()
        self._sleep = sleep or asyncio.sleep
        self.response_timeout = response_timeout
        self.init_second_timeout = init_second_timeout
        self.upload_end_timeout = upload_end_timeout
        self.activation_ready_timeout = activation_ready_timeout
        self._initialized = False
        self.status: MatrixStatus | None = None

    def feed_notification(self, raw: bytes) -> None:
        """Decode a raw notification and enqueue every complete inner payload."""
        for inner in self._decoder.feed(raw):
            try:
                self._rx.put_nowait(inner)
            except asyncio.QueueFull:
                _LOGGER.warning("Dropping Matrix notification because the receive queue is full")
                break

    async def initialize(self, now: datetime) -> MatrixStatus:
        """Send the full init sequence and require two valid EA 81 statuses."""
        async with self._lock:
            self._initialized = False
            self._drain_rx("before init")
            await self._write_inner(b"\x0c", command=False)
            await self._send(time_sync_command(now))
            await self._send(b"\xea\x81\x8a\x8b\x59")
            first = await self._wait(
                _is_ea81,
                self.response_timeout,
                "first EA 81",
            )
            parse_status(first)
            second = await self._wait(
                _is_ea81,
                self.init_second_timeout,
                "second EA 81",
            )
            self.status = parse_status(second)
            self._initialized = True
            return self.status

    async def power(self, on: bool) -> MatrixStatus:
        """Set power and wait for its status acknowledgement."""
        async with self._lock:
            self._begin_command()
            await self._send(power_command(on))
            return await self._read_status_ack("power")

    async def brightness(self, value: int) -> MatrixStatus:
        """Set brightness 0-100 and wait for its status acknowledgement."""
        async with self._lock:
            self._begin_command()
            command = brightness_command(value)
            await self._send(command)
            return await self._read_status_ack("brightness")

    async def speed(self, value: int) -> None:
        """Set GIF speed 1-100; the protocol has no acknowledgement."""
        async with self._lock:
            self._begin_command()
            await self._send(speed_command(value))

    async def clock(self, style: int) -> None:
        """Show clock style 0-7; the protocol has no acknowledgement."""
        async with self._lock:
            self._begin_command()
            await self._send(clock_command(style))

    async def upload_gif(self, gif: bytes, *, speed: int = 50) -> UploadResult:
        """Cache-check and either activate immediately or upload then activate."""
        async with self._lock:
            self._begin_command()
            activation = speed_command(speed)
            digest = gif_digest(gif)
            await self._send(cache_check_command(digest))
            response = await self._wait(
                _prefix(0x15, 0xEA, 0x05),
                self.response_timeout,
                "EA 05 cache check",
            )
            if len(response) < 4 or response[3] not in (0x00, 0x01):
                raise MatrixProtocolError(f"invalid cache check response: {response.hex()}")
            cached = response[3] == 0x01
            metadata = gif_metadata(len(gif), digest)
            blob = content_blob(digest, metadata, gif)
            if not cached:
                segment_count = (len(blob) + self._max_segment - 1) // self._max_segment
                if segment_count > 256:
                    raise ValueError(
                        f"upload needs {segment_count} segments at ATT MTU limit "
                        f"{self._max_segment}; lower the image size or raise the MTU"
                    )
                await self._send(frame_header_command(len(blob)))
                await self._wait(
                    _prefix(0x15, 0xE0, 0x30),
                    self.response_timeout,
                    "E0 30 frame header",
                )
                for index in range(segment_count):
                    start = index * self._max_segment
                    chunk = blob[start : start + self._max_segment]
                    await self._send(segment_command(index, chunk))
                    await self._sleep(SEGMENT_PAUSE_SECONDS)
                await self._send(b"\xe0\x33")
                await self._wait(
                    _prefix(0x15, 0xE0, 0x33),
                    self.upload_end_timeout,
                    "E0 33 end marker",
                )
                await self._sleep(UPLOAD_SETTLE_SECONDS)
                await self._send(b"\xe0\x1e\x00")
                await self._send(b"\xe0\x1e\x00")
                await self._send(activation)
                try:
                    await self._wait(
                        _prefix(0x15, 0xEA, 0x24),
                        self.activation_ready_timeout,
                        "EA 24 activation ready",
                    )
                except TimeoutError:
                    _LOGGER.debug("Matrix panel did not send optional EA 24 after activation")
            else:
                await self._send(activation)
            await self._sleep(ACTIVATION_SETTLE_SECONDS)
            return UploadResult(cached=cached, digest=digest, blob_size=len(blob))

    def _require_initialized(self) -> None:
        if not self._initialized or self.status is None:
            raise MatrixProtocolError("Matrix session is not initialized")

    def _begin_command(self) -> None:
        self._require_initialized()
        self._drain_rx("before command")

    def _drain_rx(self, reason: str) -> None:
        drained = 0
        while True:
            try:
                self._rx.get_nowait()
            except asyncio.QueueEmpty:
                break
            drained += 1
        if drained:
            _LOGGER.debug("Dropped %s stale Matrix notification(s) %s", drained, reason)

    async def _write_inner(self, inner: bytes, *, command: bool = True) -> None:
        payload = b"\x0a" + inner if command else inner
        await self._transport.write(self._framer.wrap(payload))

    async def _send(self, command: bytes) -> None:
        await self._write_inner(command, command=True)

    async def _read_status_ack(self, label: str) -> MatrixStatus:
        inner = await self._wait(_status_ack, self.response_timeout, f"{label} status")
        self.status = parse_status(inner)
        return self.status

    async def _wait(
        self,
        matcher: Callable[[bytes], bool],
        wait_seconds: float,
        label: str,
    ) -> bytes:
        if wait_seconds <= 0:
            raise TimeoutError(f"no {label} reply within {wait_seconds:g}s")
        try:
            async with asyncio.timeout(wait_seconds):
                while True:
                    inner = await self._rx.get()
                    if _is_ea81(inner):
                        try:
                            self.status = parse_status(inner)
                        except MatrixProtocolError as err:
                            if matcher(inner):
                                raise
                            _LOGGER.warning(
                                "Ignoring malformed unsolicited Matrix EA 81 frame: %s", err
                            )
                    if matcher(inner):
                        return inner
        except TimeoutError as err:
            self._drain_rx(f"after {label} timeout")
            raise TimeoutError(f"no {label} reply within {wait_seconds:g}s") from err
