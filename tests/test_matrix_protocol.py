"""Tests for the Home-Assistant-independent Matrix protocol layer."""

from __future__ import annotations

from datetime import datetime

import pytest

from custom_components.surplife_ble.core import matrix_protocol as matrix


def _status_inner(prefix: int, width: int, height: int, product: int = 0x0205) -> bytes:
    body = bytearray(
        [
            prefix,
            0xEA,
            0x81,
            0x00,
            product >> 8,
            product & 0xFF,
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
    return bytes(body)


@pytest.fixture
def status_32x16() -> bytes:
    return _status_inner(0x15, 32, 16)


@pytest.fixture
def status_90x12() -> bytes:
    return _status_inner(0x16, 90, 12)


@pytest.fixture
def status_96x16() -> bytes:
    return _status_inner(0x16, 96, 16, product=0x0000)


def test_wrap_v1_has_be16_lengths_and_sequence() -> None:
    framer = matrix.MatrixFramer()
    packet = framer.wrap(b"\x0a\xea\x81\x8a\x8b\x59")
    assert packet == bytes.fromhex("01018000000500060aea818a8b59")
    assert packet[:8] == bytes.fromhex("0101800000050006")
    assert packet[8:] == b"\x0a\xea\x81\x8a\x8b\x59"


def test_wrap_v0_has_u8_length_and_rejects_over_255_bytes() -> None:
    framer = matrix.MatrixFramer()
    packet = framer.wrap(b"\x0c", length_mode="u8")
    assert packet == bytes.fromhex("000180000000010c")
    with pytest.raises(ValueError, match="255"):
        framer.wrap(bytes(256), length_mode="u8")


def test_wrap_v1_supports_upload_sized_payload_and_sequence_wraps() -> None:
    framer = matrix.MatrixFramer()
    framer.wrap(bytes(500))
    assert framer.sequence == 257
    framer.sequence = 0xFFFF
    packet = framer.wrap(bytes(500))
    assert framer.sequence == 0
    assert packet[0:2] == b"\x00\x00"
    assert int.from_bytes(packet[6:8], "big") == 500
    assert int.from_bytes(packet[4:6], "big") == 499


def test_decode_rejects_bad_magic_length_flags_and_trailing_bytes() -> None:
    packet = matrix.MatrixFramer().wrap(b"\x0a\x01")
    for broken in (
        b"",
        bytes([2]) + packet[1:],
        packet[:2] + b"\x00\x00" + packet[4:],
        packet[:6] + b"\x00\x03" + packet[8:],
        packet + b"\x00",
        packet[:7],
    ):
        with pytest.raises(matrix.MatrixProtocolError):
            matrix.decode_frame(broken)
    v0 = matrix.MatrixFramer().wrap(b"\x0c", length_mode="u8")
    assert matrix.decode_frame(v0) == (0, b"\x0c")


def test_framer_rejects_empty_invalid_mode_and_oversized_payloads() -> None:
    framer = matrix.MatrixFramer()
    with pytest.raises(ValueError, match="one byte"):
        framer.wrap(b"")
    with pytest.raises(ValueError, match="length mode"):
        framer.wrap(b"x", length_mode="invalid")
    with pytest.raises(ValueError, match="too long"):
        framer.wrap(bytes(0x10000))


def test_decoder_rejects_oversized_invalid_and_truncated_frames() -> None:
    decoder = matrix.MatrixNotificationDecoder()
    with pytest.raises(matrix.MatrixProtocolError, match="too large"):
        decoder.feed(bytes(0x10008))
    with pytest.raises(matrix.MatrixProtocolError, match="flags"):
        decoder.feed(bytes.fromhex("020180000000010c"))
    with pytest.raises(matrix.MatrixProtocolError, match="marker"):
        decoder.feed(bytes.fromhex("010100000000010c"))
    with pytest.raises(matrix.MatrixProtocolError, match="disagree"):
        decoder.feed(bytes.fromhex("01018000000100030c"))
    frame = matrix.MatrixFramer().wrap(b"\x0c")
    assert decoder.feed(frame[:7]) == []
    assert decoder.feed(frame[7:]) == [b"\x0c"]


def test_hardware_iotbt905_notification_fixture_is_96x16() -> None:
    raw = bytes.fromhex("050880000018001915ea810000dd0623620c3200000064000060100200dd026300")
    flags, inner = matrix.decode_frame(raw)
    assert flags == 0x05
    status = matrix.parse_status(inner)
    assert status == matrix.MatrixStatus(
        power=True,
        brightness=100,
        speed=50,
        width=96,
        height=16,
        product_id=0x00DD,
    )
    assert matrix.is_matrix_status(status)


def test_notification_decoder_reassembles_arbitrary_splits_and_concatenation() -> None:
    framer = matrix.MatrixFramer()
    first = framer.wrap(_status_inner(0x15, 32, 16))
    second = framer.wrap(_status_inner(0x16, 32, 16))
    decoder = matrix.MatrixNotificationDecoder()
    combined = first + second
    assert decoder.feed(combined[:3]) == []
    assert decoder.feed(combined[3:21]) == []
    assert decoder.feed(combined[21:]) == [first[8:], second[8:]]


def test_time_sync_is_deterministic_and_checksummed() -> None:
    command = matrix.time_sync_command(datetime(2026, 12, 28, 13, 14, 15))
    assert command == bytes.fromhex("10141a0c1c0d0e0f01000fa0")
    assert sum(command[:-1]) & 0xFF == command[-1]


@pytest.mark.parametrize(
    ("fixture", "width", "height", "product"),
    [
        ("status_32x16", 32, 16, 0x0205),
        ("status_90x12", 90, 12, 0x0205),
        ("status_96x16", 96, 16, 0x0000),
    ],
)
def test_parse_status_extracts_geometry_and_state(
    request: pytest.FixtureRequest,
    fixture: str,
    width: int,
    height: int,
    product: int,
) -> None:
    status = matrix.parse_status(request.getfixturevalue(fixture))
    assert status == matrix.MatrixStatus(
        power=True,
        brightness=50,
        speed=50,
        width=width,
        height=height,
        product_id=product,
    )


@pytest.mark.parametrize(
    "inner",
    [
        b"",
        bytes.fromhex("15ea81"),
        _status_inner(0x15, 0, 16),
        _status_inner(0x15, 32, 0),
        _status_inner(0x15, 32, 16)[:7] + b"\x99" + _status_inner(0x15, 32, 16)[8:],
        _status_inner(0x15, 32, 16)[:14] + b"\xff" + _status_inner(0x15, 32, 16)[15:],
        b"\x10" + _status_inner(0x15, 32, 16)[1:],
    ],
)
def test_parse_status_rejects_malformed_or_out_of_range_status(inner: bytes) -> None:
    with pytest.raises(matrix.MatrixProtocolError):
        matrix.parse_status(inner)


def test_matrix_product_signature_is_strict() -> None:
    assert matrix.is_matrix_status(matrix.MatrixStatus(True, 50, 50, 96, 16, 0))
    assert not matrix.is_matrix_status(matrix.MatrixStatus(True, 50, 50, 90, 12, 0))
    assert not matrix.is_matrix_status(matrix.MatrixStatus(True, 50, 50, 96, 16, 0x1234))


def test_builders_validate_digest_metadata_and_size_boundaries() -> None:
    with pytest.raises(ValueError):
        matrix.gif_metadata(1, b"short")
    with pytest.raises(ValueError):
        matrix.content_blob(b"short", b"{}", b"x")
    with pytest.raises(ValueError, match="metadata"):
        matrix.content_blob(b"d" * 16, bytes(0x10000), b"x")
    with pytest.raises(ValueError):
        matrix.cache_check_command(b"short")
    with pytest.raises(ValueError, match="32-bit"):
        matrix.frame_header_command(0)
    with pytest.raises(ValueError, match="32-bit"):
        matrix.frame_header_command(0x100000000)


def test_control_builders_validate_and_clamp_supported_ranges() -> None:
    assert matrix.power_command(True) == bytes.fromhex("e0010023") + bytes(10)
    assert matrix.power_command(False)[:4] == bytes.fromhex("e0010024")
    assert matrix.brightness_command(42) == bytes.fromhex("e001000100002a002a0000000000")
    assert matrix.speed_command(1) == bytes.fromhex("ea070001")
    assert matrix.speed_command(100) == bytes.fromhex("ea070064")
    assert matrix.clock_command(7) == bytes.fromhex("ea10070200")
    with pytest.raises(ValueError):
        matrix.speed_command(0)
    with pytest.raises(ValueError):
        matrix.brightness_command(101)
    with pytest.raises(ValueError):
        matrix.clock_command(8)


def test_upload_builders_use_digest_blob_metadata_and_segment_index() -> None:
    gif = b"GIF89a" + bytes(range(32))
    digest = matrix.gif_digest(gif)
    meta = matrix.gif_metadata(len(gif), digest)
    blob = matrix.content_blob(digest, meta, gif)
    assert blob[:4] == bytes.fromhex("ea230103")
    assert blob[4:20] == digest
    assert int.from_bytes(blob[20:22], "big") == len(meta)
    assert blob[22 + len(meta) :] == gif
    assert matrix.cache_check_command(digest) == b"\xea\x05\x01" + digest
    assert matrix.frame_header_command(len(blob)) == (
        b"\xe0\x30" + len(blob).to_bytes(4, "big") + b"\xea\x23"
    )
    chunk = bytes(490)
    segment = matrix.segment_command(3, chunk)
    assert segment[:2] == b"\xe0\x32"
    assert segment[2:9] == bytes.fromhex("01ea0000000003")
    assert segment[9:] == chunk
    with pytest.raises(ValueError):
        matrix.segment_command(0, bytes(491))
    with pytest.raises(ValueError):
        matrix.segment_command(256, b"x")
