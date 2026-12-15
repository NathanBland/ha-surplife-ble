from __future__ import annotations

import json
from pathlib import Path

import pytest

from custom_components.surplife_ble.core.framing import checksum_valid
from custom_components.surplife_ble.core.protocol import (
    classic_power,
    classic_rgb,
    classify_packet,
    experimental_e122_fill,
    extended_e0_rgb,
    iotbt_3b_brightness,
    iotbt_3b_hsv,
    iotbt_3b_rgb,
    iotbt_3b_white,
    iotbt_e0_rgb,
    iotbt_e0_white,
    iotbt_e1_animation,
    iotbt_e1_pixels,
    iotbt_e1_segment_rgb,
    iotbt_e1_segments,
    iotbt_power,
    iotbt_zone_power,
    parse_state,
    probe_frames,
    swap_hue,
    swap_rgb,
)

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "protocol_packets.json").read_text(encoding="utf-8")
)


def test_probe_matrix_contains_iotbt_query_and_all_transports() -> None:
    frames = probe_frames()
    assert len(frames) == 12
    assert {frame.transport for frame in frames} == {
        "raw",
        "magichome2",
        "magichome2-len-plus-2",
    }
    assert any(frame.payload == bytes.fromhex("ea818a8b") for frame in frames)
    assert any(frame.payload == bytes.fromhex("818a8b40") for frame in frames)


def test_classic_floor_lamp_classification_and_state() -> None:
    packet = bytes.fromhex(FIXTURES["classic_floor_lamp"]["state_hex"])
    resolution, inner, framing = classify_packet(packet)  # type: ignore[misc]
    assert inner == packet
    assert framing == "raw"
    assert resolution.model_num == 0x0E
    assert resolution.codec == "classic-9byte"
    assert {"warm-white", "cool-white"}.issubset(resolution.capabilities)

    state = parse_state(packet)
    assert state is not None
    assert state.power is True
    assert state.rgb == (255, 0, 0)
    assert state.firmware_version == 9


@pytest.mark.parametrize(
    ("fixture_name", "model"),
    [("extended_b6", 0xB6), ("extended_unknown_77", 0x77)],
)
def test_extended_state_uses_frame_shape_not_registration(fixture_name: str, model: int) -> None:
    packet = bytes.fromhex(FIXTURES[fixture_name]["state_hex"])
    classified = classify_packet(packet)
    assert classified is not None
    resolution, _inner, _framing = classified
    assert resolution.frame_family == "extended-ea81"
    assert resolution.codec == "extended-custom"
    assert resolution.model_num == model

    state = parse_state(packet)
    assert state is not None
    assert state.model_num == model
    assert state.led_count == 100


def test_unknown_ea81_layout_remains_control_locked() -> None:
    packet = bytearray(bytes.fromhex(FIXTURES["dx23012_iotbt144"]["state_hex"]))
    packet[4] = 0x0B  # not a known segment product
    packet[5] = 0x34
    classified = classify_packet(bytes(packet))
    assert classified is not None
    resolution, _inner, _framing = classified
    assert resolution.codec == "unresolved-ea81"
    assert "rgb" not in resolution.capabilities


def test_dx23012_mesh_address_does_not_change_codec() -> None:
    packet = bytearray(bytes.fromhex(FIXTURES["dx23012_iotbt144"]["state_hex"]))
    packet[3:5] = bytes.fromhex("1234")
    classified = classify_packet(bytes(packet))
    assert classified is not None
    resolution, _inner, _framing = classified
    assert resolution.codec == "iotbt-ea81"


def test_dx23012_odd_hue_packed_bit_does_not_change_codec() -> None:
    packet = bytes.fromhex("ea810100aa0923240150f00ee02f006405001dffffffff01000000")
    classified = classify_packet(packet)
    assert classified is not None
    resolution, _inner, _framing = classified
    assert resolution.codec == "iotbt-ea81"
    state = parse_state(packet)
    assert state is not None
    assert state.rgb == (120, 60, 5)


def test_physical_dx23012_json_response_is_authoritative() -> None:
    fixture = FIXTURES["dx23012_iotbt144"]
    packet = bytes.fromhex(fixture["wrapped_response_hex"])
    classified = classify_packet(packet)
    assert classified is not None
    resolution, inner, framing = classified
    assert inner.hex() == fixture["state_hex"]
    assert framing.endswith("/json-payload")
    assert resolution.frame_family == "extended-ea81"
    assert resolution.codec == "iotbt-ea81"
    assert resolution.model_num is None
    assert resolution.firmware_version is None
    assert "rgb" in resolution.capabilities
    assert "brightness" in resolution.capabilities
    assert "power" in resolution.capabilities

    state = parse_state(packet)
    assert state is not None
    assert state.power is True
    assert state.rgb is not None
    assert state.brightness is not None
    assert state.led_count is not None


def test_e122_matches_open_pr_golden_packet() -> None:
    expected = bytes.fromhex(FIXTURES["e122_uniform_red"]["inner_hex"])
    assert experimental_e122_fill(255, 0, 0) == expected
    assert len(expected) == 107


def test_classic_commands_are_checksummed() -> None:
    assert classic_power(True).hex() == "71230fa3"
    assert checksum_valid(classic_power(False))
    rgb = classic_rgb(255, 0, 0, nine_byte=True)
    assert len(rgb) == 9
    assert checksum_valid(rgb)


def test_invalid_packet_is_not_classified() -> None:
    assert classify_packet(bytes.fromhex("810e2361")) is None


# ---------------------------------------------------------------------------
# IOTBT DX23012 codec tests
# ---------------------------------------------------------------------------

# Authoritative off-state from the physical DX23012.
IOTBT_OFF = bytes.fromhex("ea810100aa0924256f50f0006464006405001dffffffff01000000")
# Red at 25% brightness (hue=0, sat=100, bright=25).
IOTBT_RED_DIM = bytes.fromhex("ea810100aa0923240150f0006419006405001dffffffff01000000")
# Blue at 100% brightness (hue=120, sat=100, bright=100).
IOTBT_BLUE = bytes.fromhex("ea810100aa0923240150f0786464006405001dffffffff01000000")
# White mode at 100% brightness.
IOTBT_WHITE = bytes.fromhex("ea810100aa0923256f50f0786464006405001dffffffff01000000")


def test_iotbt_state_decodes_power() -> None:
    state = parse_state(IOTBT_OFF)
    assert state is not None
    assert state.power is False
    state = parse_state(IOTBT_RED_DIM)
    assert state is not None
    assert state.power is True


def test_iotbt_state_decodes_hsv() -> None:
    state = parse_state(IOTBT_RED_DIM)
    assert state is not None
    assert state.rgb is not None
    # Red at full saturation, 25% brightness: R=64, G=0, B=0.
    assert state.rgb[0] > 50
    assert state.rgb[1] == 0
    assert state.rgb[2] == 0
    # Brightness 25% = 0x19 → ~64/255
    assert 50 < state.brightness < 80


def test_iotbt_state_decodes_blue() -> None:
    state = parse_state(IOTBT_BLUE)
    assert state is not None
    assert state.rgb is not None
    assert state.rgb[2] > 200  # blue dominant
    assert state.brightness > 200  # 100%


def test_iotbt_state_decodes_white_mode() -> None:
    state = parse_state(IOTBT_WHITE)
    assert state is not None
    assert state.power is True
    assert state.white > 0  # white mode should report white brightness


def test_iotbt_state_color_mode_has_no_white() -> None:
    state = parse_state(IOTBT_RED_DIM)
    assert state is not None
    assert state.white == 0  # color mode should not report white


def test_iotbt_white_mode_requires_0x6f_sub_mode() -> None:
    non_white = bytearray(IOTBT_WHITE)
    non_white[8] = 0x70
    state = parse_state(bytes(non_white))
    assert state is not None
    assert state.animation_model is None
    assert state.white == 0


def test_iotbt_e0_rgb_encodes_hue_in_180_scale() -> None:
    """IOTBT uses 0-180 hue (half degrees), not 0-255 like extended-custom."""
    # Red: hue=0 in both scales.
    cmd = iotbt_e0_rgb(255, 0, 0, 100)
    assert cmd[0] == 0xE0
    assert cmd[4] == 0  # hue=0 for red
    assert cmd[5] == 100  # saturation=100%
    assert cmd[6] == 100  # brightness=100%


def test_iotbt_e0_rgb_blue_hue_is_120() -> None:
    """Blue is hue 240° → 120 in the 0-180 scale."""
    cmd = iotbt_e0_rgb(0, 0, 255, 100)
    assert cmd[4] == 120  # hue=120 for blue in 0-180 scale


def test_iotbt_e0_rgb_differs_from_extended() -> None:
    """The IOTBT encoder uses 0-180 hue while extended-custom uses 0-255."""
    iotbt_cmd = iotbt_e0_rgb(0, 0, 255, 100)
    ext_cmd = extended_e0_rgb(0, 0, 255, 100)
    # The hue byte should differ: 120 (IOTBT) vs ~170 (extended 0-255).
    assert iotbt_cmd[4] != ext_cmd[4]
    assert iotbt_cmd[4] == 120


def test_iotbt_power_matches_app_switch_led_v3() -> None:
    # e0 01 {preview} 3b {open} 00x5 {gradient:3} {delay:2}
    assert iotbt_power(True) == bytes.fromhex("e001003b2300000000000000000000")
    assert iotbt_power(False) == bytes.fromhex("e001003b2400000000000000000000")


def test_iotbt_power_encodes_preview_gradient_and_delay() -> None:
    cmd = iotbt_power(True, preview=1, gradient=0x010203, delay=0x0405)
    assert cmd == bytes.fromhex("e001013b2300000000000102030405")


def test_iotbt_zone_power_keeps_legacy_form() -> None:
    assert iotbt_zone_power(True) == bytes.fromhex("e0010023" + "00" * 10)
    assert iotbt_zone_power(False) == bytes.fromhex("e0010024" + "00" * 10)


def test_iotbt_e0_white_uses_white_rgb() -> None:
    cmd = iotbt_e0_white(50)
    # White = (255,255,255) → hue=0, sat=0, brightness=50
    assert cmd[4] == 0  # hue=0
    assert cmd[5] == 0  # saturation=0
    assert cmd[6] == 50  # brightness=50%


def test_iotbt_3b_rgb_starts_with_3b_a1() -> None:
    cmd = iotbt_3b_rgb(255, 0, 0, 50)
    assert cmd[0] == 0x3B
    assert cmd[1] == 0xA1


def test_iotbt_3b_rgb_has_valid_checksum() -> None:
    cmd = iotbt_3b_rgb(255, 0, 0, 50)
    assert checksum_valid(cmd)


def test_iotbt_3b_rgb_red_hue_is_zero() -> None:
    cmd = iotbt_3b_rgb(255, 0, 0, 50)
    # packed = (0 << 7) | 100 = 100 = 0x0064
    assert cmd[2] == 0x00  # hs_hi
    assert cmd[3] == 0x64  # hs_lo
    assert cmd[4] == 50  # brightness


def test_iotbt_3b_rgb_blue_hue_packed() -> None:
    cmd = iotbt_3b_rgb(0, 0, 255, 50)
    # packed = (240 << 7) | 100 = 30820 = 0x7864
    assert cmd[2] == 0x78  # hs_hi
    assert cmd[3] == 0x64  # hs_lo


def test_iotbt_3b_rgb_includes_rgb_bytes() -> None:
    cmd = iotbt_3b_rgb(255, 128, 0, 50)
    # RGB at positions 7, 8, 9
    assert cmd[7] == 255
    assert cmd[8] == 128
    assert cmd[9] == 0


def test_iotbt_3b_white_starts_with_3b_b1() -> None:
    cmd = iotbt_3b_white(50)
    assert cmd[0] == 0x3B
    assert cmd[1] == 0xB1


def test_iotbt_3b_white_has_valid_checksum() -> None:
    cmd = iotbt_3b_white(50)
    assert checksum_valid(cmd)


def test_iotbt_3b_white_encodes_brightness() -> None:
    cmd = iotbt_3b_white(75)
    # brightness at position 6
    assert cmd[6] == 75


def test_iotbt_3b_brightness_starts_with_3b_01() -> None:
    cmd = iotbt_3b_brightness(50)
    assert cmd[0] == 0x3B
    assert cmd[1] == 0x01


def test_iotbt_3b_brightness_has_valid_checksum() -> None:
    cmd = iotbt_3b_brightness(50)
    assert checksum_valid(cmd)


def test_iotbt_3b_brightness_encodes_value() -> None:
    cmd = iotbt_3b_brightness(60)
    # value at positions 4 and 6
    assert cmd[4] == 60
    assert cmd[6] == 60


# ---------------------------------------------------------------------------
# E1 03 segment color command (verified on physical DX23012, 2026-08-26)
# ---------------------------------------------------------------------------

# Verified frame: blue at 40% brightness, 20 segments.
# Header: E1 03 00 14 00 00 14
# Record: A1 78 64 28  (hue=120, sat=100, bright=40)
E1_03_BLUE_40 = (
    bytes.fromhex("e1030014000014")
    + bytes.fromhex("a1786428") * 20
)


def test_iotbt_e1_segment_rgb_matches_verified_blue_40_frame() -> None:
    cmd = iotbt_e1_segment_rgb(0, 0, 255, 40)
    assert cmd == E1_03_BLUE_40


def test_iotbt_e1_segment_rgb_header_is_correct() -> None:
    cmd = iotbt_e1_segment_rgb(255, 0, 0, 100)
    assert cmd[0] == 0xE1
    assert cmd[1] == 0x03
    assert cmd[2] == 0x00
    assert cmd[3] == 20  # segment count
    assert cmd[4] == 0x00
    assert cmd[5] == 0x00
    assert cmd[6] == 20  # segment count repeated


def test_iotbt_e1_segment_rgb_frame_length() -> None:
    # 7-byte header + 20 * 4-byte records = 87 bytes.
    cmd = iotbt_e1_segment_rgb(255, 0, 0, 100)
    assert len(cmd) == 87


def test_iotbt_e1_segment_rgb_records_repeat_segment_count_times() -> None:
    cmd = iotbt_e1_segment_rgb(255, 0, 0, 100)
    body = cmd[7:]
    assert len(body) == 20 * 4
    # Every 4-byte record starts with A1.
    for i in range(0, len(body), 4):
        assert body[i] == 0xA1


def test_iotbt_e1_segment_rgb_red_hue_is_zero() -> None:
    cmd = iotbt_e1_segment_rgb(255, 0, 0, 50)
    record = cmd[7:11]
    assert record[0] == 0xA1
    assert record[1] == 0  # hue=0 for red
    assert record[2] == 100  # saturation=100%
    assert record[3] == 50  # brightness=50%


def test_iotbt_e1_segment_rgb_blue_hue_is_240() -> None:
    cmd = iotbt_e1_segment_rgb(0, 0, 255, 100)
    record = cmd[7:11]
    assert record[1:3] == bytes.fromhex("7864")


def test_iotbt_e1_segment_rgb_preserves_odd_hue_bit() -> None:
    cmd = iotbt_e1_segment_rgb(255, 123, 0, 100)
    record = cmd[7:11]
    assert record[1:3] == bytes.fromhex("0ee4")


def test_iotbt_e1_segment_rgb_white_is_saturation_zero() -> None:
    cmd = iotbt_e1_segment_rgb(255, 255, 255, 80)
    record = cmd[7:11]
    assert record[1] == 0  # hue=0
    assert record[2] == 0  # saturation=0 for white
    assert record[3] == 80  # brightness=80%


def test_iotbt_e1_segment_rgb_rejects_invalid_segment_count() -> None:
    with pytest.raises(ValueError):
        iotbt_e1_segment_rgb(255, 0, 0, 100, segment_count=0)
    with pytest.raises(ValueError):
        iotbt_e1_segment_rgb(255, 0, 0, 100, segment_count=256)


def test_iotbt_e1_segment_rgb_clamps_brightness() -> None:
    cmd = iotbt_e1_segment_rgb(255, 0, 0, 200)
    assert cmd[10] == 100  # clamped to 100
    cmd_low = iotbt_e1_segment_rgb(255, 0, 0, -5)
    assert cmd_low[10] == 0  # clamped to 0


def test_byte_to_percent_clamps() -> None:
    from custom_components.surplife_ble.core.protocol import byte_to_percent

    assert byte_to_percent(255) == 100
    assert byte_to_percent(300) == 100
    assert byte_to_percent(-5) == 0


CURTAIN_STATE = bytes.fromhex("ea810100c20323620164f00000000000010190000001020300")


def test_an_experimental_curtain_product_is_flagged() -> None:
    state = bytearray(CURTAIN_STATE)
    state[4] = 0xAC  # product 172 uses the curtainLightE2 protocol
    classified = classify_packet(bytes(state))
    assert classified is not None
    assert "experimental" in classified[0].capabilities


def test_parse_state_returns_none_for_unknown_or_bad_curtain_data() -> None:
    from unittest.mock import patch

    assert parse_state(b"\x00\x01\x02") is None
    with patch(
        "custom_components.surplife_ble.core.protocol.curtain_c2.parse_state",
        return_value=None,
    ):
        assert parse_state(CURTAIN_STATE) is None


def test_an_unresolved_ea81_layout_reports_power_only() -> None:
    state = bytearray(20)
    state[0:2] = b"\xea\x81"
    state[4] = 0x01
    state[5] = 0x01
    classified = classify_packet(bytes(state))
    assert classified is not None
    assert classified[0].codec == "unresolved-ea81"
    parsed = parse_state(bytes(state))
    assert parsed is not None
    assert parsed.rgb is None


def test_original_66_frames_parse() -> None:
    frame = bytes((0x66, 0x04, 0x23, 0x41, 0x21, 0x00, 10, 20, 30, 5, 0x99))
    classified = classify_packet(frame)
    assert classified is not None
    assert classified[0].frame_family == "original-66"
    parsed = parse_state(frame)
    assert parsed is not None
    assert parsed.power is True
    assert parsed.rgb == (10, 20, 30)
    assert parsed.brightness == 30


def test_classic_and_original_builders() -> None:
    from custom_components.surplife_ble.core.protocol import (
        classic_white,
        original_power,
    )

    assert original_power(True) == bytes((0xCC, 0x23, 0x33))
    assert original_power(False) == bytes((0xCC, 0x24, 0x33))
    assert len(classic_rgb(1, 2, 3, nine_byte=True)) == 9
    assert len(classic_rgb(1, 2, 3, nine_byte=False)) == 8
    assert classic_white(300, nine_byte=True)[4:6] == bytes((255, 255))
    assert checksum_valid(classic_white(10, nine_byte=False))
    assert len(classic_white(10, nine_byte=False)) == 8


def test_iotbt_e0_3b_and_e2_color_builders() -> None:
    from custom_components.surplife_ble.core.protocol import iotbt_e0_3b_rgb, iotbt_e2_rgb

    command = iotbt_e0_3b_rgb(255, 0, 0, 150)
    assert len(command) == 15
    assert command[7] == 100
    assert command[10:13] == bytes((255, 0, 0))

    assert iotbt_e2_rgb(9, 9, 9, 100)[2] == 0  # white
    assert iotbt_e2_rgb(255, 250, 250, 100)[2] == 0  # too pale to have a hue
    colored = iotbt_e2_rgb(0, 0, 255, 100)
    assert colored[2] != 0
    assert colored[3] == 0xE0 | 31
    assert iotbt_e2_rgb(0, 0, 255, 0)[3] == 0xE0


def test_e1_segment_builder_rejects_bad_input() -> None:
    from custom_components.surplife_ble.core.protocol import iotbt_e1_segments

    with pytest.raises(ValueError):
        iotbt_e1_segments([], 50)
    with pytest.raises(ValueError):
        iotbt_e1_segments([(1, 2, 3)], brightness=[50, 60])
    with pytest.raises(ValueError):
        iotbt_e1_segments([(1, 2)], 50)
    assert iotbt_e1_segments([(1, 2, 3), (4, 5, 6)], brightness=[10, 20])[:7] == bytes.fromhex(
        "e1030002000002"
    )


def test_symphony_config_edges() -> None:
    from custom_components.surplife_ble.core.framing import with_checksum
    from custom_components.surplife_ble.core.protocol import parse_symphony_config

    good = with_checksum(bytes((0x00, 0x63, 0x00, 0x30, 0x00, 0x06, 0x01, 0x02, 0x00, 0x03)))
    profile = parse_symphony_config(good)
    assert profile is not None
    assert profile.segment_count == 6
    assert parse_symphony_config(good[:-1] + bytes(((good[-1] + 1) & 0xFF,))) is None
    no_segments = with_checksum(bytes((0x00, 0x63, 0x00, 0x30, 0x00, 0x00, 1, 2, 0, 3)))
    assert parse_symphony_config(no_segments) is None
    assert parse_symphony_config(b"\x00\x01") is None


def test_extended_builders_and_transport() -> None:
    from custom_components.surplife_ble.core.protocol import (
        extended_e0_white,
        extended_zone_power_off,
        frame_for_transport,
    )

    assert extended_e0_white(50) == extended_e0_rgb(255, 255, 255, 50)
    assert extended_zone_power_off(0x23)[:4] == bytes((0xE0, 0x01, 0x00, 0x23))
    with pytest.raises(ValueError):
        extended_zone_power_off(0x10)
    fill = experimental_e122_fill(0, 0, 0, white=255)
    assert fill[7:12] == bytes((0, 100, 0, 0, 100))
    with pytest.raises(ValueError):
        frame_for_transport(b"\x01", "carrier-pigeon", 1)


def test_e1_color_pixel_and_playlist_builders_reject_bad_input() -> None:
    from custom_components.surplife_ble.core.protocol import (
        _e1_color_record,
        iotbt_e1_animation,
        iotbt_e1_pixels,
        iotbt_e1_playlist,
    )

    with pytest.raises(ValueError):
        _e1_color_record((1, 2))
    with pytest.raises(ValueError):
        iotbt_e1_pixels([])
    with pytest.raises(ValueError):
        iotbt_e1_pixels([(1, 2, 3)], mode=300)
    with pytest.raises(ValueError):
        iotbt_e1_playlist([])
    with pytest.raises(ValueError):
        iotbt_e1_playlist([(b"\xe1\x02\x00", 5)])
    step = iotbt_e1_animation(1, [(255, 0, 0)])
    with pytest.raises(ValueError):
        iotbt_e1_playlist([(step + bytes(256), 5)])
    with pytest.raises(ValueError):
        iotbt_e1_playlist([(step, 0)])


# Captured from product 170 on 2026-12-06.
IOTBT_SCRIBBLE = bytes.fromhex("ea810100aa0923660528f0006464006405001dffffffff01000000")
IOTBT_REMOTE_SOLID = bytes.fromhex("ea810100aa0923256e28f0006464000005001dffffffff01000000")


def test_iotbt_scribble_state_keeps_control() -> None:
    classified = classify_packet(IOTBT_SCRIBBLE)
    assert classified is not None
    resolution, _inner, _framing = classified
    assert resolution.codec == "iotbt-ea81"
    assert "segments" in resolution.capabilities
    state = parse_state(IOTBT_SCRIBBLE)
    assert state is not None
    assert state.power is True
    assert state.pixel_mode == 0x05
    assert state.animation_model is None
    assert state.white == 0


def test_iotbt_remote_solid_color_is_not_white() -> None:
    state = parse_state(IOTBT_REMOTE_SOLID)
    assert state is not None
    assert state.white == 0
    assert state.animation_model is None
    assert state.pixel_mode is None
    assert state.segment_mode == "remote_color"
    # The frame doesn't carry the remote's color, so none is made up.
    assert state.rgb is None


@pytest.mark.parametrize(
    ("frame", "mode", "has_color"),
    [
        ("ea810100aa0923240150f0786464006405001dffffffff01000000", "color", True),
        ("ea810100aa0923254b28f0006464006405001dffffffff01000000", "animation", True),
        ("ea810100aa0923256f32f0006464006405001dffffffff01000000", "white", True),
        ("ea810100aa0923660128f0006464006405001dffffffff01000000", "pixels", False),
        ("ea810100aa0923600350f0006464006405001dffffffff01000000", "playlist", False),
        ("ea810100aa0923610350f0006464006405001dffffffff01000000", "unknown", False),
    ],
)
def test_iotbt_segment_modes(frame: str, mode: str, has_color: bool) -> None:
    state = parse_state(bytes.fromhex(frame))
    assert state is not None
    assert state.segment_mode == mode
    assert (state.rgb is not None) is has_color


def test_unknown_mode_on_a_segment_lamp_keeps_control() -> None:
    packet = bytearray(IOTBT_SCRIBBLE)
    packet[7] = 0x61
    packet[11:14] = b"\xff\xff\xff"  # values out of range in an unknown mode
    classified = classify_packet(bytes(packet))
    assert classified is not None
    resolution, _inner, _framing = classified
    assert resolution.codec == "iotbt-ea81"
    assert "segments" in resolution.capabilities
    assert any("0x61" in note for note in resolution.notes)
    state = parse_state(bytes(packet))
    assert state is not None
    assert state.pixel_mode is None


def test_unknown_mode_on_an_unknown_product_stays_locked() -> None:
    packet = bytearray(IOTBT_SCRIBBLE)
    packet[4] = 0xFE  # not in the product table
    packet[7] = 0x61
    classified = classify_packet(bytes(packet))
    assert classified is not None
    assert classified[0].codec == "unresolved-ea81"


def test_scribble_mode_on_an_unknown_product_is_recognized() -> None:
    packet = bytearray(IOTBT_SCRIBBLE)
    packet[4] = 0xFE
    classified = classify_packet(bytes(packet))
    assert classified is not None
    assert classified[0].codec == "iotbt-ea81"
    assert "segments" not in classified[0].capabilities


# Captured from IOTBT17E Bethlehem star (product 2, led_version 7) in issue #18.
IOTBT_LED_V7_STAR = bytes.fromhex("ea810000020723250332000000640000000030010000001e010030")


def test_iotbt_led_version_7_star_classification_and_state() -> None:
    classified = classify_packet(IOTBT_LED_V7_STAR)
    assert classified is not None
    resolution, _inner, _framing = classified
    assert resolution.codec == "iotbt-ea81"
    assert resolution.product_id == 2
    assert {"rgb", "brightness", "power"}.issubset(resolution.capabilities)
    assert "segments" not in resolution.capabilities

    state = parse_state(IOTBT_LED_V7_STAR)
    assert state is not None
    assert state.power is True
    assert state.rgb == (255, 255, 255)
    assert state.brightness == 255
    assert state.white == 0
    assert state.led_count == 48
    assert state.product_id == 2
    assert state.animation_model == 3
    assert state.segment_mode == "animation"


def test_iotbt_led_version_7_unknown_mode_stays_locked() -> None:
    packet = bytearray(IOTBT_LED_V7_STAR)
    packet[7] = 0x61
    classified = classify_packet(bytes(packet))
    assert classified is not None
    assert classified[0].codec == "unresolved-ea81"


# Captured from IOTBTB77, an Idena 30521 (DUL100LRGBRCT) 100 LED RGB string sold in
# Germany and driven by the Surplife app. Product 170, firmware 0x5B, led_version 0x0A.
# The lamp was in white mode with a sub-mode the integration does not know (0x78), so
# the frame carries no usable color.
IOTBT_LED_V10_STRING = bytes.fromhex("ea810100aa0a23257850f00064640000010064ffffffff02000000")


def test_iotbt_led_version_10_string_classification_and_state() -> None:
    classified = classify_packet(IOTBT_LED_V10_STRING)
    assert classified is not None
    resolution, _inner, _framing = classified
    assert resolution.codec == "iotbt-ea81"
    assert resolution.product_id == 170
    assert {"rgb", "brightness", "power", "segments"}.issubset(resolution.capabilities)

    state = parse_state(IOTBT_LED_V10_STRING)
    assert state is not None
    assert state.power is True
    assert state.brightness == 255
    assert state.white == 0
    assert state.product_id == 170
    # The string has 100 LEDs, which is what the frame reports: the layout is the
    # verified DX23012 one, only the led_version byte differs.
    assert state.led_count == 100
    # Unknown white sub-mode, so the color is reported as unknown rather than guessed.
    assert state.rgb is None
    assert state.segment_mode == "unknown"


def test_led_version_10_still_needs_a_plausible_frame_on_unknown_products() -> None:
    """Widening the version gate must not let every 0x0A frame through.

    A product that is not a registered symphony lamp still has to show a known mode
    byte and in-range color values.
    """
    locked = bytearray(IOTBT_LED_V10_STRING)
    locked[4] = 0x0B  # an unregistered product
    locked[7] = 0x61  # and a mode byte the integration does not know
    classified = classify_packet(bytes(locked))
    assert classified is not None
    assert classified[0].codec == "unresolved-ea81"

    # The same unregistered product is accepted once the frame is plausible.
    plausible = bytearray(IOTBT_LED_V10_STRING)
    plausible[4] = 0x0B
    classified = classify_packet(bytes(plausible))
    assert classified is not None
    assert classified[0].codec == "iotbt-ea81"


def test_a_segment_lamp_with_a_new_led_version_is_recognized() -> None:
    """The same controller ships on strips with other LED versions (0x0A, 0x0B...)."""
    packet = bytearray(bytes.fromhex(FIXTURES["dx23012_iotbt144"]["state_hex"]))
    packet[5] = 0x0B
    classified = classify_packet(bytes(packet))
    assert classified is not None
    assert classified[0].codec == "iotbt-ea81"
    assert "segments" in classified[0].capabilities


@pytest.mark.parametrize(("position", "value"), [(11, 0xFF), (13, 0xC8)])
def test_a_segment_lamp_with_a_new_led_version_needs_in_range_colors(
    position: int, value: int
) -> None:
    packet = bytearray(bytes.fromhex(FIXTURES["dx23012_iotbt144"]["state_hex"]))
    packet[5] = 0x0B
    packet[position] = value
    classified = classify_packet(bytes(packet))
    assert classified is not None
    assert classified[0].codec == "unresolved-ea81"


# A classic 9-byte frame, which carries raw red, green and blue, and an extended frame,
# which carries a hue: the swap has to come back out of both.
CLASSIC_RED_STATE = bytes.fromhex("810e23610010ff0000000900f01b")
EXTENDED_ORANGE_STATE = bytes.fromhex(
    "ea810100770923250350f00be46400000100640000008003000000"
)


def test_color_swap_swaps_two_channels_and_undoes_itself() -> None:
    """Each swap exchanges two channels, leaves the third, and is its own inverse."""
    assert swap_rgb((10, 20, 30), "rg") == (20, 10, 30)
    assert swap_rgb((10, 20, 30), "gb") == (10, 30, 20)
    assert swap_rgb((10, 20, 30), "rb") == (30, 20, 10)

    for swap in ("rg", "gb", "rb"):
        assert swap_rgb(swap_rgb((10, 20, 30), swap), swap) == (10, 20, 30)

    # The default, and anything unknown, changes nothing.
    assert swap_rgb((10, 20, 30)) == (10, 20, 30)
    assert swap_rgb((10, 20, 30), "none") == (10, 20, 30)
    assert swap_rgb((10, 20, 30), "nonsense") == (10, 20, 30)


def test_color_swap_mirrors_the_hue_for_colors_that_never_were_rgb() -> None:
    """Scene colors arrive as hues; there the same swap is a mirror."""
    # Red and green trade places; the two hues with R == G stay put.
    assert swap_hue(0, "rg") == 120
    assert swap_hue(120, "rg") == 0
    assert swap_hue(60, "rg") == 60  # yellow
    assert swap_hue(240, "rg") == 240  # blue
    assert swap_hue(swap_hue(200, "rg"), "rg") == 200

    assert swap_hue(120, "gb") == 240
    assert swap_hue(0, "gb") == 0  # red
    assert swap_hue(180, "gb") == 180  # cyan

    assert swap_hue(0, "rb") == 240
    assert swap_hue(120, "rb") == 120  # green
    assert swap_hue(300, "rb") == 300  # magenta

    assert swap_hue(0) == 0
    assert swap_hue(0, "none") == 0
    assert swap_hue(0, "nonsense") == 0

    # The hue mirror and the channel swap are the same operation in two
    # representations, so an animation's colors and its scene hues agree.
    for hue, rgb in ((0, (255, 0, 0)), (120, (0, 255, 0)), (240, (0, 0, 255))):
        mirrored = iotbt_e1_animation(1, [], hsv=[(hue, 100, 100)], swap="rg")
        reordered = iotbt_e1_animation(1, [], hsv=[(swap_hue(hue, "rg"), 100, 100)])
        assert mirrored == reordered
        assert swap_rgb(rgb, "rg") == {0: (0, 255, 0), 120: (255, 0, 0), 240: (0, 0, 255)}[hue]


def test_color_swap_reaches_every_color_command() -> None:
    """Asking a swapped light for red must build the frame that asks for green.

    This holds whatever the codec puts on the wire: the classic lights send raw
    channels, the E0/E1/3B ones send a hue. A channel swap leaves the largest and
    smallest value alone, so saturation and value don't move either way.
    """
    red = (255, 0, 0)
    green = (0, 255, 0)
    builders = [
        lambda rgb, swap: classic_rgb(*rgb, nine_byte=True, swap=swap),
        lambda rgb, swap: classic_rgb(*rgb, nine_byte=False, swap=swap),
        lambda rgb, swap: extended_e0_rgb(*rgb, 100, swap),
        lambda rgb, swap: iotbt_e0_rgb(*rgb, 100, swap),
        lambda rgb, swap: iotbt_3b_rgb(*rgb, 100, swap),
        lambda rgb, swap: iotbt_3b_hsv(*rgb, 100, swap=swap),
        lambda rgb, swap: experimental_e122_fill(*rgb, swap=swap),
        lambda rgb, swap: iotbt_e1_segment_rgb(*rgb, 100, segment_count=2, swap=swap),
        lambda rgb, swap: iotbt_e1_segments([rgb, rgb], 100, swap=swap),
        lambda rgb, swap: iotbt_e1_animation(1, [rgb], swap=swap),
        lambda rgb, swap: iotbt_e1_pixels([rgb] * 4, swap=swap),
    ]
    for build in builders:
        assert build(red, "rg") == build(green, "none")
        assert build(red, "rg") != build(red, "none")
        # Lights without the option are untouched, and so is an unknown value.
        assert build(red, "none") == build(red, "nonsense")


def test_color_swap_comes_back_out_when_reading_state() -> None:
    """Read-back undoes the swap, whether the frame carries channels or a hue."""
    cases = (
        (CLASSIC_RED_STATE, (255, 0, 0)),  # raw channels
        (EXTENDED_ORANGE_STATE, (255, 94, 0)),  # a hue, extended-ea81
        (IOTBT_BLUE, (0, 0, 255)),  # a hue, iotbt-ea81
    )
    for packet, plain_rgb in cases:
        plain = parse_state(packet)
        assert plain is not None and plain.rgb == plain_rgb
        for swap in ("rg", "gb", "rb"):
            swapped = parse_state(packet, swap)
            assert swapped is not None and swapped.rgb is not None
            # What comes out is the stored color with the two channels exchanged...
            assert swapped.rgb == swap_rgb(plain_rgb, swap)
            # ...and reading it twice brings it back, because the swap is an involution.
            assert swap_rgb(swapped.rgb, swap) == plain_rgb
        assert parse_state(packet, "none") == plain
