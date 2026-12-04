import json

import pytest

from custom_components.surplife_ble.core.framing import (
    FLUX_WRAPPER,
    NotificationReassembler,
    SequenceCounter,
    additive_checksum,
    candidate_payloads,
    checksum_valid,
    segment_magichome,
    unwrap_flux,
    unwrap_magichome,
    with_checksum,
    wrap_magichome,
)


def test_checksum_round_trip() -> None:
    payload = bytes.fromhex("818a8b")
    assert additive_checksum(payload) == 0x96
    assert with_checksum(payload) == bytes.fromhex("818a8b96")
    assert checksum_valid(bytes.fromhex("818a8b96"))
    assert not checksum_valid(bytes.fromhex("818a8b97"))
    assert not checksum_valid(b"")


def test_magichome_wrappers_are_explicit() -> None:
    inner = bytes.fromhex("ea818a8b")
    standard = wrap_magichome(inner, 3)
    plus_two = wrap_magichome(inner, 4, length_bias=2)
    family_0b = wrap_magichome(inner, 5, command_family=0x0B)

    assert standard.hex() == "000380000004050aea818a8b"
    assert plus_two.hex() == "000480000006050aea818a8b"
    assert family_0b.hex() == "000580000004050bea818a8b"
    assert unwrap_magichome(standard) == (inner, "magichome2:length_delta=0")
    assert unwrap_magichome(plus_two) == (inner, "magichome2:length_delta=2")
    assert any(payload == inner for payload, _description in candidate_payloads(standard))


def test_sequence_rollover() -> None:
    sequence = SequenceCounter(0xFE)
    assert sequence.next() == 0xFF
    assert sequence.next() == 0
    assert sequence.next() == 1


def test_wrapped_notification_reassembly() -> None:
    inner = bytes.fromhex("ea810100b60924660164f000000000640500640000002002010003")
    packet = wrap_magichome(inner, 7)
    reassembler = NotificationReassembler()
    assert reassembler.feed(packet[:11]) == []
    assert reassembler.feed(packet[11:]) == [packet]


def test_json_wrapped_iotbt_payload_is_extracted() -> None:
    packet = bytes.fromhex(
        "041e8000004d4e0a7b22636f6465223a302c227061796c6f6164223a"
        "2245413831303130304141303932333235364635304630303036343634"
        "3030363430353030314446464646464646463031303030303030227d"
    )
    expected = bytes.fromhex("ea810100aa0923256f50f0006464006405001dffffffff01000000")
    assert any(payload == expected for payload, _description in candidate_payloads(packet))


def test_extended_notification_reassembly() -> None:
    packet = bytes.fromhex("ea810100b60924660164f00000000064050064000000200201000003")
    reassembler = NotificationReassembler()
    assert reassembler.feed(packet[:20]) == []
    assert reassembler.feed(packet[20:]) == [packet]


def test_unknown_notifications_are_preserved() -> None:
    reassembler = NotificationReassembler()
    assert reassembler.feed(bytes.fromhex("010203")) == [bytes.fromhex("010203")]


def test_wrap_and_segment_reject_out_of_range_headers() -> None:
    with pytest.raises(ValueError, match="sequence"):
        wrap_magichome(b"\x01", 256)
    with pytest.raises(ValueError, match="too long"):
        wrap_magichome(b"", 0, length_bias=0x10000)
    with pytest.raises(ValueError, match="command_family"):
        wrap_magichome(b"\x01", 0, command_family=256)
    with pytest.raises(ValueError, match="too small"):
        segment_magichome(b"\x00" * 20, 0, command_family=0x0B, max_frame_length=8)
    with pytest.raises(ValueError, match="sequence"):
        segment_magichome(b"\x00" * 20, 256, command_family=0x0B, max_frame_length=12)
    with pytest.raises(ValueError, match="too long"):
        segment_magichome(b"\x00" * 0x10000, 0, command_family=0x0B, max_frame_length=244)


def test_unwrap_rejects_short_bodies_and_odd_length_fields() -> None:
    assert unwrap_magichome(bytes((0, 1, 0x80, 0, 0, 5, 0, 0x0B))) is None  # length byte 0
    assert unwrap_magichome(bytes((0, 1, 0x80, 0, 0, 9, 3, 0x0B)) + b"\x01\x02") is None


def test_flux_and_json_wrappers_are_unwrapped() -> None:
    inner = b"\x81\x8a\x8b"
    flux = FLUX_WRAPPER + b"\x00\x01\x00\x00" + len(inner).to_bytes(2, "big") + inner + b"\x00"
    assert unwrap_flux(flux) == inner
    assert unwrap_flux(FLUX_WRAPPER + b"\x00\x01\x00\x00\x00\x09" + inner) is None
    assert (inner, "raw/flux-wrapper") in candidate_payloads(flux)

    document = json.dumps({"payload": inner.hex()}).encode()
    assert (inner, "raw/json-payload") in candidate_payloads(document)
    assert candidate_payloads(b"{not json") == [(b"{not json", "raw")]
    assert candidate_payloads(b'["list"]') == [(b'["list"]', "raw")]


def test_reassembler_drops_lost_segments_and_handles_other_frames() -> None:
    payload = bytes(range(30))
    frames = segment_magichome(payload, 7, command_family=0x0B, max_frame_length=12)
    reassembler = NotificationReassembler()
    assert reassembler.feed(frames[0]) == []
    assert reassembler.feed(frames[2]) == []  # frame 1 was lost: the command is dropped
    assert reassembler.feed(b"") == []

    reassembler.reset()
    assert reassembler.feed(b"\x81\x8a\x8b") == []
    assert reassembler.feed(bytes(11)) == [b"\x81\x8a\x8b" + bytes(11)]

    reassembler.reset()
    bad = bytes((0, 1, 0x80, 0, 0, 1, 0, 0x0B))  # length byte 0
    assert reassembler.feed(bad) == [bad]

    reassembler.reset()
    frame = wrap_magichome(b"\x01\x02\x03\x04", 1)
    assert reassembler.feed(frame[:9]) == []
    assert reassembler.feed(frame[9:]) == [frame]


def test_segmented_frames_reassemble_and_short_ones_stay_whole() -> None:
    from custom_components.surplife_ble.core.framing import NotificationReassembler

    assert segment_magichome(b"\x01\x02", 1, max_frame_length=20, command_family=0x0A) == [
        wrap_magichome(b"\x01\x02", 1, command_family=0x0A)
    ]
    payload = bytes(range(60))
    frames = segment_magichome(payload, 7, max_frame_length=20, command_family=0x0A)
    assert len(frames) > 2
    reassembler = NotificationReassembler()
    results = [reassembler.feed(frame) for frame in frames]
    assert results[-1] == [payload]
    assert all(result == [] for result in results[:-1])


def test_reassembler_skips_acks_and_takes_short_ea81_states() -> None:
    from custom_components.surplife_ble.core.framing import (
        CTRL_TYPE_ACK,
        MAGIC_MARKER,
        NotificationReassembler,
    )

    reassembler = NotificationReassembler()
    ack = bytes((CTRL_TYPE_ACK, 0x01)) + MAGIC_MARKER + bytes(3)
    assert reassembler.feed(ack) == []
    short_state = b"\xea\x81" + bytes(19)
    assert reassembler.feed(short_state) == [short_state]


def test_a_command_family_prefix_is_a_candidate() -> None:
    inner = b"\x81\x01\x02"
    assert any(
        candidate == inner and framing.endswith("command-family")
        for candidate, framing in candidate_payloads(b"\x0a" + inner)
    )
