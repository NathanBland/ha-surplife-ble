"""Protocol classification, state parsing, and conservative command encoders."""

from __future__ import annotations

import colorsys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from . import curtain_c2
from .framing import candidate_payloads, checksum_valid, with_checksum, wrap_magichome
from .models import LightState, ProtocolResolution, StripProfile
from .products import CURTAIN_EXPERIMENTAL, curtain_product, is_symphony_e1_product

QUERY_LED_BLE = bytes.fromhex("ef0177")
QUERY_CLASSIC = bytes.fromhex("818a8b96")
QUERY_CLASSIC_IOTBT = bytes.fromhex("818a8b40")
QUERY_EXTENDED = bytes.fromhex("ea818a8b")

POWER_ON = 0x23
POWER_OFF = 0x24
MODEL_FLOOR_LAMP_RGBCW = 0x0E
KNOWN_EXTENDED_MODELS = {0x77, 0x82, 0xB6}
# EA 81 bytes 3-4 (big-endian) are the device product ID.
CURTAIN_C2_CODEC = "iotbt-ea81-curtain-c2"

# IOTBT DX23012 state field positions, confirmed by state-diff captures
# on 2026-08-26/27. See docs/CAPTURE_WORKFLOW.md and statediff.py.
IOTBT_POS_POWER = 6
IOTBT_POS_COLOR_WHITE_MODE = 7
IOTBT_POS_COLOR_TEMP = 8
IOTBT_POS_HUE = 11
IOTBT_POS_SATURATION = 12
IOTBT_POS_BRIGHTNESS = 13
# White level in percent. The lamp keeps it in color mode too.
IOTBT_POS_WHITE_BRIGHTNESS = 15
IOTBT_COLOR_MODE = 0x24
IOTBT_WHITE_MODE = 0x25
IOTBT_WHITE_SUB_MODE = 0x6F
# Byte 7 is 0x25 for white, animations and the remote's solid colors. Byte 8
# then holds the sub-mode: 0x6F for white, 0x6E for a color picked on the remote
# (the frame doesn't carry that color: bytes 11-13 keep the last one set over
# Bluetooth), or the running E1 01 animation model.
IOTBT_REMOTE_COLOR_SUB_MODE = 0x6E
# Byte 7 is 0x66 while an E1 04 pixel drawing ("Scribble") plays; byte 8 is then
# the drawing's play mode plus one (01 static, 02 flowing, 05 twinkling stars
# breathe, confirmed on product 170).
IOTBT_PIXEL_MODE = 0x66
# Byte 7 is 0x60 while an E1 02 playlist plays. Byte 8 changes with each step;
# its meaning isn't known yet.
IOTBT_PLAYLIST_MODE = 0x60
IOTBT_KNOWN_MODES = (
    IOTBT_COLOR_MODE,
    IOTBT_WHITE_MODE,
    IOTBT_PIXEL_MODE,
    IOTBT_PLAYLIST_MODE,
)
# Byte 5 (led_version) values confirmed on hardware to use the 27-byte DX23012
# EA 81 layout: 0x09 (DX23012 floor lamp, product 170), 0x07 (Bethlehem star,
# product 2) and 0x0A (Idena 30521 / DUL100LRGBRCT 100 LED RGB string, product 170).
# A product that isn't a known segment lamp needs one of these. A known segment
# lamp with another value is accepted when its color fields are in range.
IOTBT_STATE_LED_VERSIONS = (0x07, 0x09, 0x0A)
IOTBT_POS_SUB_MODE = 8
IOTBT_ANIMATION_MODELS = range(1, 103)

# Swapped color channels on the light itself.
#
# Some lights are wired GRB (or with green/blue, or red/blue, swapped) while their
# controller assumes RGB, so red comes out green. The correction is a swap of the two
# channels, which is its own inverse: applying it to what is sent and to what is read
# back leaves Home Assistant reporting the color that was asked for.
#
# Every color command in this module takes (red, green, blue), whatever it puts on the
# wire - raw channels for the classic lights, a hue for the E0/E1/3B ones. Swapping the
# channels at the input is right for both, because a channel swap leaves the largest and
# smallest value alone: saturation and value don't move, only the hue does. So one
# helper covers every codec, and it is applied where a color enters or leaves this
# module rather than inside the encoders.
#
# The exception is a color that arrives as a hue and never was an RGB triple - the saved
# app scenes in core/moods.py. In hue space the same swap is a mirror about the two hues
# it leaves alone, which is what COLOR_SWAPS holds:
#
#   "rg"  red/green swapped: yellow 60 and blue 240 stay put   -> 120 - h
#   "gb"  green/blue swapped: red 0 and cyan 180 stay put      -> 360 - h
#   "rb"  red/blue swapped: green 120 and magenta 300 stay put -> 240 - h
#
# The value travels as a keyword from the light's own client, so every light carries its
# own, the way a curtain carries its color calibration.
COLOR_SWAPS: Final = {"none": None, "rg": 120, "gb": 360, "rb": 240}
NO_COLOR_SWAP: Final = "none"
_CHANNEL_ORDERS: Final = {"rg": (1, 0, 2), "gb": (0, 2, 1), "rb": (2, 1, 0)}


def swap_rgb(rgb: Sequence[int], swap: str = NO_COLOR_SWAP) -> tuple[int, int, int]:
    """Swap two channels of an (r, g, b) triple. Unknown values change nothing."""
    order = _CHANNEL_ORDERS.get(swap)
    red, green, blue = rgb
    if order is None:
        return (red, green, blue)
    channels = (red, green, blue)
    return (channels[order[0]], channels[order[1]], channels[order[2]])


def swap_hue(hue: int, swap: str = NO_COLOR_SWAP) -> int:
    """Mirror a hue (0-359), for a color that never was an RGB triple.

    The same swap as :func:`swap_rgb`, for the saved app scenes. Unknown values change
    nothing.
    """
    mirror = COLOR_SWAPS.get(swap)
    return hue if mirror is None else (mirror - hue) % 360

# IOTBT command prefixes (v2/v3 unified format).
IOTBT_CMD_PREFIX = 0x3B
IOTBT_CMD_RGB = 0xA1
IOTBT_CMD_WHITE = 0xB1
IOTBT_CMD_BRIGHTNESS = 0x01
IOTBT_CMD_E0_PREFIX = 0xE0
IOTBT_CMD_E0_ZONE = 0x01
IOTBT_CMD_E0_RGB_OP = 0xC1
IOTBT_CMD_TELINK_PREFIX = 0xE2
IOTBT_CMD_TELINK_OP = 0x0B
IOTBT_CMD_FILLER = 0x1E

# E1 03 app-style segment color command (verified on DX23012, 2026-08-26).
# See docs/DX23012_PROTOCOL_FINDINGS.md.
IOTBT_CMD_E1_PREFIX = 0xE1
IOTBT_CMD_E1_SEGMENT_OP = 0x03
IOTBT_CMD_E1_SEGMENT_RECORD = 0xA1
IOTBT_SEGMENT_COUNT = 20
# E1 01 symphony animation ("custom mode") command, from the app's
# buildSymphonyCustomHEXCommand. See docs/protocol-apk-1.6.5.md section 10.
IOTBT_CMD_E1_ANIMATION_OP = 0x01
IOTBT_ANIMATION_MAX_COLORS = 16
# E1 02 playlist and E1 04 pixel frame ("Scribble"), from app logcat captures
# (2026-12-02). See docs/effects-catalog.md.
IOTBT_CMD_E1_PLAYLIST_OP = 0x02
IOTBT_PLAYLIST_MAX_STEPS = 16
IOTBT_CMD_E1_PIXELS_OP = 0x04
IOTBT_PIXEL_POINTS = 29  # what the app's Scribble page shows for DX23012 lamps

# BLE command ID (the wrapper's "family" byte) for the unified 3B/E0/E1 light
# commands. The Surplife app's ble_dp_cmd.json gives bright_value_v2 opcode 11,
# and IOTBT04F disconnects on 0x0A. See docs/protocol-apk-1.6.5.md section 3.
IOTBT_COMMAND_FAMILY = 0x0B

# get_symp_config_v2: asks a symphony device for its strip layout.
SYMPHONY_CONFIG_QUERY = with_checksum(bytes.fromhex("631221f0"))
SYMPHONY_CONFIG_RESPONSE_LENGTH = 11

# LED chip names from the app's symphonyIC table (subset). Others show by index.
SYMPHONY_IC_NAMES = {
    1: "universal",
    2: "SM16703P",
    3: "WS2812E",
    4: "UC1903B",
    5: "universal RGBW",
    6: "ASL14040",
    7: "IC2811F",
    8: "RGBW TM1814",
    9: "universal RGBCW",
    21: "WS2805 (RGBCW)",
}


@dataclass(frozen=True, slots=True)
class ProbeFrame:
    name: str
    payload: bytes
    transport: str


def clamp(value: int, minimum: int, maximum: int) -> int:
    return max(minimum, min(maximum, value))


def byte_to_percent(value: int) -> int:
    return round(clamp(value, 0, 255) * 100 / 255)


def probe_frames(sequence_start: int = 1) -> list[ProbeFrame]:
    """Return ordered, low-risk state-query candidates."""
    raw = [
        ("led-ble-raw", QUERY_LED_BLE),
        ("classic-raw", QUERY_CLASSIC),
        ("classic-iotbt-raw", QUERY_CLASSIC_IOTBT),
        ("extended-raw", QUERY_EXTENDED),
    ]
    frames = [ProbeFrame(name, payload, "raw") for name, payload in raw]
    for name, payload in raw:
        frames.append(
            ProbeFrame(
                f"{name.removesuffix('-raw')}-magichome2",
                payload,
                "magichome2",
            )
        )
        frames.append(
            ProbeFrame(
                f"{name.removesuffix('-raw')}-magichome2-len-plus-2",
                payload,
                "magichome2-len-plus-2",
            )
        )
    return frames


def _plausible_iotbt_color(candidate: bytes) -> bool:
    """True when the hue, saturation and brightness fields are in range."""
    packed_hs = candidate[IOTBT_POS_HUE] << 8 | candidate[IOTBT_POS_SATURATION]
    return (
        packed_hs >> 7 < 360
        and (candidate[IOTBT_POS_SATURATION] & 0x7F) <= 100
        and candidate[IOTBT_POS_BRIGHTNESS] <= 100
    )


def _is_iotbt_state(candidate: bytes) -> bool:
    """True for the DX23012-style EA 81 state frame.

    A known symphony segment lamp stays recognized in any mode, so a mode set by the
    app or remote (a pixel drawing, a music mode) doesn't lock Home Assistant out.
    Its LED version (byte 5) varies with the strip, so an unlisted one is accepted
    when the color fields are in range. Other products need a listed LED version, a
    known mode byte and in-range color fields.
    """
    if len(candidate) < 27:
        return False
    listed_version = candidate[5] in IOTBT_STATE_LED_VERSIONS
    if is_symphony_e1_product(candidate[4]):
        return listed_version or _plausible_iotbt_color(candidate)
    return (
        listed_version
        and candidate[IOTBT_POS_COLOR_WHITE_MODE] in IOTBT_KNOWN_MODES
        and _plausible_iotbt_color(candidate)
    )


def classify_packet(packet: bytes) -> tuple[ProtocolResolution, bytes, str] | None:
    """Classify raw or wrapped state data without trusting vendor names."""
    for candidate, framing in candidate_payloads(packet):
        if len(candidate) >= 20 and candidate[:2] == b"\xea\x81":
            layout_byte = candidate[4]
            capabilities = {"power", "extended-state"}
            notes = ["Extended frame shape selected independently of model registration."]
            curtain = curtain_product(candidate[3] << 8 | layout_byte)
            if curtain is not None:
                # See docs/IOTBT_CURTAIN_0xC2_FINDINGS.md.
                model_num = None
                firmware = None
                codec = CURTAIN_C2_CODEC
                confidence = 0.90
                capabilities.update({"rgb", "brightness", "curtain"})
                if curtain == CURTAIN_EXPERIMENTAL:
                    capabilities.add("experimental")
                    notes.append(
                        "Surplife curtain light; the 0xC2 curtain protocol is assumed and "
                        "not yet verified on this product."
                    )
                else:
                    notes.append("IOTBT symphony curtain (product 0xC2).")
            elif layout_byte in KNOWN_EXTENDED_MODELS:
                model_num = layout_byte
                firmware = candidate[5]
                codec = "extended-custom"
                confidence = 0.95
                capabilities.update({"rgb", "brightness", "candidate-white"})
            elif _is_iotbt_state(candidate):
                model_num = None
                firmware = None
                codec = "iotbt-ea81"
                confidence = 0.95
                capabilities.update({"rgb", "brightness", "candidate-white", "power"})
                notes.append(
                    "IOTBT EA 81 layout matches the verified DX23012 state signature."
                )
                mode = candidate[IOTBT_POS_COLOR_WHITE_MODE]
                if mode not in IOTBT_KNOWN_MODES:
                    notes.append(
                        f"Unrecognized mode byte {mode:#04x} (set by the app or remote); "
                        "control stays available."
                    )
                if is_symphony_e1_product(layout_byte):
                    capabilities.add("segments")
            else:
                model_num = None
                firmware = None
                codec = "unresolved-ea81"
                confidence = 0.50
                notes.append("Unknown EA 81 layout. Control remains locked.")
            if model_num == 0xB6:
                capabilities.add("candidate-e122")
                notes.append("E1 22 remains experimental for this physical lamp.")
            return (
                ProtocolResolution(
                    frame_family="extended-ea81",
                    codec=codec,
                    confidence=confidence,
                    model_num=model_num,
                    firmware_version=firmware,
                    capabilities=capabilities,
                    source_packet_hex=candidate.hex(),
                    notes=notes,
                    product_id=layout_byte,
                ),
                candidate,
                framing,
            )
        if len(candidate) == 14 and candidate[0] == 0x81 and checksum_valid(candidate):
            model_num = candidate[1]
            capabilities = {"power", "rgb", "brightness", "classic-state"}
            codec = "classic-9byte" if model_num == MODEL_FLOOR_LAMP_RGBCW else "classic-8byte"
            if model_num == MODEL_FLOOR_LAMP_RGBCW:
                capabilities.update({"warm-white", "cool-white"})
            return (
                ProtocolResolution(
                    frame_family="classic-81",
                    codec=codec,
                    confidence=0.98,
                    model_num=model_num,
                    firmware_version=candidate[10],
                    capabilities=capabilities,
                    source_packet_hex=candidate.hex(),
                ),
                candidate,
                framing,
            )
        if len(candidate) >= 11 and candidate[0] == 0x66:
            return (
                ProtocolResolution(
                    frame_family="original-66",
                    codec="original-ledenet",
                    confidence=0.75,
                    model_num=candidate[1],
                    capabilities={"power", "rgb"},
                    source_packet_hex=candidate.hex(),
                    notes=["Original response has no reliable checksum."],
                ),
                candidate,
                framing,
            )
    return None


def _iotbt_segment_mode(state: bytes, animating: bool, is_white_mode: bool) -> str:
    """Name what a segment lamp's EA 81 frame says it is showing."""
    mode = state[IOTBT_POS_COLOR_WHITE_MODE]
    if mode == IOTBT_COLOR_MODE:
        return "color"
    if animating:
        return "animation"
    if is_white_mode:
        return "white"
    if mode == IOTBT_WHITE_MODE and state[IOTBT_POS_SUB_MODE] == IOTBT_REMOTE_COLOR_SUB_MODE:
        return "remote_color"
    if mode == IOTBT_PIXEL_MODE:
        return "pixels"
    if mode == IOTBT_PLAYLIST_MODE:
        return "playlist"
    return "unknown"


def parse_state(packet: bytes, swap: str = NO_COLOR_SWAP) -> LightState | None:
    """Normalize a supported state response.

    ``swap`` is the light's channel swap. Every branch of :func:`_decode_state`
    produces an (r, g, b) triple, whether the frame carries raw channels or a
    hue, so undoing the swap once on the way out covers all of them. The swap is
    its own inverse, so this is the same operation the encoders apply on the way in.
    """
    state = _decode_state(packet)
    if state is not None and state.rgb is not None:
        state.rgb = swap_rgb(state.rgb, swap)
    return state


def _decode_state(packet: bytes) -> LightState | None:
    """Decode a state response, without the channel swap."""
    classified = classify_packet(packet)
    if classified is None:
        return None
    resolution, state, _framing = classified
    if resolution.frame_family == "classic-81":
        rgb = (state[6], state[7], state[8])
        brightness = max(rgb) if any(rgb) else max(state[9], state[11])
        return LightState(
            power=state[2] == POWER_ON,
            rgb=rgb,
            brightness=brightness,
            white=max(state[9], state[11]),
            model_num=state[1],
            firmware_version=state[10],
            raw_hex=state.hex(),
        )
    if resolution.frame_family == "extended-ea81":
        if resolution.codec == CURTAIN_C2_CODEC:
            curtain = curtain_c2.parse_state(state)
            if curtain is None:
                return None
            return LightState(
                power=curtain.power,
                raw_hex=state.hex(),
                product_id=curtain.product_id,
                mode=curtain.mode,
                effect=curtain.effect,
                play_mode=curtain.byte8 if curtain.mode == curtain_c2.MODE_DIY else None,
                speed=curtain.speed,
            )
        if resolution.codec == "unresolved-ea81":
            return LightState(
                power=state[IOTBT_POS_POWER] == POWER_ON,
                raw_hex=state.hex(),
            )
        if resolution.codec == "iotbt-ea81":
            packed_hs = state[IOTBT_POS_HUE] << 8 | state[IOTBT_POS_SATURATION]
            hue = clamp(packed_hs >> 7, 0, 359) / 360
            saturation = clamp(packed_hs & 0x7F, 0, 100) / 100
            value = clamp(state[IOTBT_POS_BRIGHTNESS], 0, 100) / 100
            red_f, green_f, blue_f = colorsys.hsv_to_rgb(hue, saturation, value)
            animating = (
                state[IOTBT_POS_COLOR_WHITE_MODE] == IOTBT_WHITE_MODE
                and state[IOTBT_POS_SUB_MODE] in IOTBT_ANIMATION_MODELS
            )
            is_white_mode = (
                state[IOTBT_POS_COLOR_WHITE_MODE] == IOTBT_WHITE_MODE
                and state[IOTBT_POS_SUB_MODE] == IOTBT_WHITE_SUB_MODE
            )
            white_percent = (
                clamp(state[IOTBT_POS_WHITE_BRIGHTNESS], 0, 100) if is_white_mode else 0
            )
            brightness_percent = white_percent if is_white_mode else value * 100
            segment_mode = _iotbt_segment_mode(state, animating, is_white_mode)
            # Bytes 11-13 only hold the color while the lamp shows one HA can read.
            # Anywhere else they keep the last color sent over Bluetooth, which
            # would be stale, so the color is left unknown.
            color_known = segment_mode in ("color", "animation", "white")
            return LightState(
                power=state[IOTBT_POS_POWER] == POWER_ON,
                rgb=(
                    (round(red_f * 255), round(green_f * 255), round(blue_f * 255))
                    if color_known
                    else None
                ),
                brightness=round(brightness_percent * 255 / 100),
                white=round(white_percent * 255 / 100),
                model_num=None,
                firmware_version=None,
                led_count=state[18] if len(state) > 18 else None,
                raw_hex=state.hex(),
                product_id=state[4],
                animation_model=state[IOTBT_POS_SUB_MODE] if animating else None,
                pixel_mode=(
                    state[IOTBT_POS_SUB_MODE]
                    if state[IOTBT_POS_COLOR_WHITE_MODE] == IOTBT_PIXEL_MODE
                    else None
                ),
                segment_mode=segment_mode,
            )
        hue = clamp(state[11], 0, 180) * 2 / 360
        saturation = clamp(state[12], 0, 100) / 100
        value = clamp(state[13], 0, 100) / 100
        red_f, green_f, blue_f = colorsys.hsv_to_rgb(hue, saturation, value)
        white_percent = state[15] if state[15] <= 100 else 0
        return LightState(
            power=state[6] == POWER_ON,
            rgb=(round(red_f * 255), round(green_f * 255), round(blue_f * 255)),
            brightness=round(value * 255),
            white=round(white_percent * 255 / 100),
            model_num=state[4],
            firmware_version=state[5],
            led_count=state[18] if len(state) > 18 else None,
            raw_hex=state.hex(),
        )
    if resolution.frame_family == "original-66":
        return LightState(
            power=state[2] == POWER_ON,
            rgb=(state[6], state[7], state[8]),
            brightness=max(state[6], state[7], state[8], state[9]),
            white=state[9],
            model_num=state[1],
            raw_hex=state.hex(),
        )
    return None


def classic_power(turn_on: bool) -> bytes:
    return with_checksum(bytes((0x71, POWER_ON if turn_on else POWER_OFF, 0x0F)))


def original_power(turn_on: bool) -> bytes:
    return bytes((0xCC, POWER_ON if turn_on else POWER_OFF, 0x33))


def classic_rgb(
    red: int, green: int, blue: int, *, nine_byte: bool, swap: str = NO_COLOR_SWAP
) -> bytes:
    red, green, blue = swap_rgb((red, green, blue), swap)
    channels = [0x31, clamp(red, 0, 255), clamp(green, 0, 255), clamp(blue, 0, 255), 0]
    if nine_byte:
        channels.extend((0, 0xF0, 0x0F))
    else:
        channels.extend((0xF0, 0x0F))
    return with_checksum(bytes(channels))


def classic_white(brightness: int, *, nine_byte: bool) -> bytes:
    white = clamp(brightness, 0, 255)
    channels = [0x31, 0, 0, 0, white]
    if nine_byte:
        channels.extend((white, 0x0F, 0x0F))
    else:
        channels.extend((0x0F, 0x0F))
    return with_checksum(bytes(channels))


def extended_e0_rgb(
    red: int, green: int, blue: int, brightness: int, swap: str = NO_COLOR_SWAP
) -> bytes:
    """Build the direct HSV command observed on MagicHome2 BLE devices."""
    red, green, blue = swap_rgb((red, green, blue), swap)
    h, s, _v = colorsys.rgb_to_hsv(
        clamp(red, 0, 255) / 255,
        clamp(green, 0, 255) / 255,
        clamp(blue, 0, 255) / 255,
    )
    return bytes(
        (
            0xE0,
            0x01,
            0x00,
            0xC1,
            round(h * 255) & 0xFF,
            round(s * 100),
            clamp(brightness, 0, 100),
            0,
            0,
            0,
            0,
            0x14,
            0,
            0,
        )
    )


def iotbt_e0_rgb(
    red: int, green: int, blue: int, brightness: int, swap: str = NO_COLOR_SWAP
) -> bytes:
    """Build an HSV command for the IOTBT DX23012.

    The IOTBT lamp uses the same E0 command format as other MagicHome2 BLE
    devices, with hue in the 0-180 scale (half degrees) matching the state
    response layout.
    """
    red, green, blue = swap_rgb((red, green, blue), swap)
    h, s, _v = colorsys.rgb_to_hsv(
        clamp(red, 0, 255) / 255,
        clamp(green, 0, 255) / 255,
        clamp(blue, 0, 255) / 255,
    )
    return bytes(
        (
            IOTBT_CMD_E0_PREFIX,
            IOTBT_CMD_E0_ZONE,
            0x00,
            IOTBT_CMD_E0_RGB_OP,
            round(h * 180) & 0xFF,
            round(s * 100),
            clamp(brightness, 0, 100),
            0,
            0,
            0,
            0,
            0x14,
            0,
            0,
        )
    )


def iotbt_e0_white(brightness: int) -> bytes:
    """Build a white-mode command for the IOTBT DX23012."""
    return iotbt_e0_rgb(255, 255, 255, brightness)


def iotbt_3b_white(brightness: int, cct: int = 0) -> bytes:
    """Build a 0x3B 0xB1 white/CCT command (v2 unified format).

    Format: 3b b1 00 00 00 {cct} {bright} 00 00 1e 00 00 {checksum}
    cct: 0-100 (0=warm, 100=cool)
    brightness: 0-100
    """
    brightness = clamp(brightness, 0, 100)
    cct = clamp(cct, 0, 100)
    payload = bytes(
        (
            IOTBT_CMD_PREFIX,
            IOTBT_CMD_WHITE,
            0x00,
            0x00,
            0x00,
            cct & 0xFF,
            brightness & 0xFF,
            0x00,
            0x00,
            IOTBT_CMD_FILLER,
            0x00,
            0x00,
        )
    )
    return with_checksum(payload)


def iotbt_3b_brightness(brightness: int) -> bytes:
    """Build a standalone 0x3B 0x01 brightness command (v2 unified format).

    Format: 3b 01 00 00 {val} 00 {val} {dly_hi} {dly_mid} {dly_lo} {grd_hi} {grd_lo} {checksum}
    """
    brightness = clamp(brightness, 0, 100)
    payload = bytes(
        (
            IOTBT_CMD_PREFIX,
            IOTBT_CMD_BRIGHTNESS,
            0x00,
            0x00,
            brightness & 0xFF,
            0x00,
            brightness & 0xFF,
            0x00,
            0x00,
            0x00,
            0x00,
            0x00,
        )
    )
    return with_checksum(payload)


def iotbt_power(
    turn_on: bool,
    *,
    preview: int = 0,
    delay: int = 0,
    gradient: int = 0,
) -> bytes:
    """Build the app's ``switch_led_v3`` power command (no checksum).

    Format: ``E0 01 {preview} 3B {open} 00 00 00 00 00 {gradient:3} {delay:2}``
    from the Surplife 1.6.5 ``wifi_dp_cmd.json``. ``open`` is 0x23 for on and
    0x24 for off, as everywhere else in the MagicHome protocol.
    """
    return bytes(
        (
            IOTBT_CMD_E0_PREFIX,
            IOTBT_CMD_E0_ZONE,
            clamp(preview, 0, 0xFF),
            IOTBT_CMD_PREFIX,
            POWER_ON if turn_on else POWER_OFF,
            0,
            0,
            0,
            0,
            0,
        )
    ) + clamp(gradient, 0, 0xFFFFFF).to_bytes(3, "big") + clamp(delay, 0, 0xFFFF).to_bytes(
        2, "big"
    )


def iotbt_zone_power(turn_on: bool) -> bytes:
    """Build the older E0 zone-power command the integration sent before 0.2.

    It lacks the ``3B`` byte of the app's ``switch_led_v3``. Kept as a fallback
    for firmware that ignores the app form.
    """
    zone = POWER_ON if turn_on else POWER_OFF
    return bytes((IOTBT_CMD_E0_PREFIX, IOTBT_CMD_E0_ZONE, 0x00, zone, *([0] * 10)))


def iotbt_3b_hsv(
    red: int, green: int, blue: int, brightness: int, *, swap: str = NO_COLOR_SWAP
) -> bytes:
    """Build the bare 0x3B 0xA1 color command the IOTBT star (product 2) accepts.

    ``3B A1 <hs hi> <hs lo> <value> 00 x8``, no checksum: the packed hue/saturation of
    the other 3B commands, without their RGB bytes. The star ignores E1 03.
    """
    red, green, blue = swap_rgb((red, green, blue), swap)
    h, s, _v = colorsys.rgb_to_hsv(
        clamp(red, 0, 255) / 255,
        clamp(green, 0, 255) / 255,
        clamp(blue, 0, 255) / 255,
    )
    packed = (round(h * 360) % 360) << 7 | round(s * 100)
    return bytes(
        (
            IOTBT_CMD_PREFIX,
            IOTBT_CMD_RGB,
            (packed >> 8) & 0xFF,
            packed & 0xFF,
            clamp(brightness, 1, 100),
        )
    ) + bytes(8)


def iotbt_3b_rgb(
    red: int, green: int, blue: int, brightness: int, swap: str = NO_COLOR_SWAP
) -> bytes:
    """Build a standalone 0x3B 0xA1 HSV color command (v2 unified format).

    This is the format used by Symphony/v5+ LEDnetWF BLE devices.
    Includes an additive checksum.
    """
    red, green, blue = swap_rgb((red, green, blue), swap)
    h, s, _v = colorsys.rgb_to_hsv(
        clamp(red, 0, 255) / 255,
        clamp(green, 0, 255) / 255,
        clamp(blue, 0, 255) / 255,
    )
    brightness = clamp(brightness, 0, 100)
    packed = (int(h * 360) << 7) | int(s * 100)
    hs_hi = (packed >> 8) & 0xFF
    hs_lo = packed & 0xFF
    payload = bytes(
        (
            IOTBT_CMD_PREFIX,
            IOTBT_CMD_RGB,
            hs_hi,
            hs_lo,
            brightness,
            0x00,
            0x00,
            clamp(red, 0, 255),
            clamp(green, 0, 255),
            clamp(blue, 0, 255),
            0x00,
            0x00,
        )
    )
    return with_checksum(payload)


def iotbt_e0_3b_rgb(red: int, green: int, blue: int, brightness: int) -> bytes:
    """Build an E0-wrapped 0x3B 0xA1 color command (v3 unified format).

    The E0 wrapper matches the working power command format (E0 01 00 ...).
    No checksum (v3 commands omit it).
    """
    h, s, _v = colorsys.rgb_to_hsv(
        clamp(red, 0, 255) / 255,
        clamp(green, 0, 255) / 255,
        clamp(blue, 0, 255) / 255,
    )
    brightness = clamp(brightness, 0, 100)
    packed = (int(h * 360) << 7) | int(s * 100)
    hs_hi = (packed >> 8) & 0xFF
    hs_lo = packed & 0xFF
    return bytes(
        (
            IOTBT_CMD_E0_PREFIX,
            IOTBT_CMD_E0_ZONE,
            0x00,
            IOTBT_CMD_PREFIX,
            IOTBT_CMD_RGB,
            hs_hi,
            hs_lo,
            brightness,
            0x00,
            0x00,
            clamp(red, 0, 255),
            clamp(green, 0, 255),
            clamp(blue, 0, 255),
            0x00,
            0x00,
        )
    )


def iotbt_e2_rgb(red: int, green: int, blue: int, brightness: int) -> bytes:
    """Build an IOTBT Telink 0xE2 hue-based color command.

    Format: [0xE2, 0x0B, hue, brightness_byte]
    - hue: 0=white, 1-240 quantized hue (24-bin)
    - brightness_byte: 0xE0 | level (level 0-31, gamma corrected)
    """
    r, g, b = clamp(red, 0, 255), clamp(green, 0, 255), clamp(blue, 0, 255)
    if r == g == b:
        hue = 0
    else:
        h, s, _v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if s < 0.05:
            hue = 0
        else:
            bin_idx = int(round((h * 360 % 360) / 360 * 24)) % 24
            hue = max(1, min(240, int(round(bin_idx * 10)) + 1))
    brightness_255 = int(clamp(brightness, 0, 100) * 255 / 100)
    level = int(round((brightness_255 / 255) ** 2.2 * 31))
    level = max(0, min(31, level))
    brightness_byte = IOTBT_CMD_E0_PREFIX | level
    return bytes((IOTBT_CMD_TELINK_PREFIX, IOTBT_CMD_TELINK_OP, hue & 0xFF, brightness_byte))


def iotbt_e1_segment_rgb(
    red: int,
    green: int,
    blue: int,
    brightness: int,
    *,
    segment_count: int = IOTBT_SEGMENT_COUNT,
    swap: str = NO_COLOR_SWAP,
) -> bytes:
    """Build the verified E1 03 app-style segment color command.

    The Android Surplife app sends this segmented HSV command to FF01. The
    DX23012 lamp persists the new color in its EA 81 state, unlike the older
    3B A1 command which only changes the physical output.

    Format:
      E1 03 00 <segment_count> 00 00 <segment_count>
      followed by ``segment_count`` copies of ``A1 <hue> <sat> <bright>``.

    Hue and saturation use a packed 16-bit field. Saturation uses the low
    seven bits. Brightness uses a separate 0-100 percent byte.

    Verified on the physical DX23012 (IOTBT144) on 2026-08-26 with 20
    segments and the 0x0A transport family. See
    docs/DX23012_PROTOCOL_FINDINGS.md.
    """
    if not 1 <= segment_count <= 255:
        raise ValueError("segment_count must be between 1 and 255")
    return iotbt_e1_segments([(red, green, blue)] * segment_count, brightness, swap=swap)


def _e1_record(rgb: Sequence[int], brightness: int, *, swap: str = NO_COLOR_SWAP) -> bytes:
    red, green, blue = swap_rgb(rgb, swap)
    h, s, _v = colorsys.rgb_to_hsv(
        clamp(red, 0, 255) / 255,
        clamp(green, 0, 255) / 255,
        clamp(blue, 0, 255) / 255,
    )
    return _e1_hsv_record(round(h * 360) % 360, round(s * 100), brightness)


def _e1_hsv_record(hue: int, saturation: int, value: int) -> bytes:
    """An E1 ``A1 <hs hi> <hs lo> <value>`` record (hue 0-359, the rest 0-100)."""
    packed_hs = clamp(hue, 0, 359) << 7 | clamp(saturation, 0, 100)
    return bytes(
        (
            IOTBT_CMD_E1_SEGMENT_RECORD,
            (packed_hs >> 8) & 0xFF,
            packed_hs & 0xFF,
            clamp(value, 0, 100),
        )
    )


def iotbt_e1_segments(
    colors: Sequence[Sequence[int]],
    brightness: int | Sequence[int],
    *,
    swap: str = NO_COLOR_SWAP,
) -> bytes:
    """Build an E1 03 frame with one color per segment.

    ``colors`` lists an (r, g, b) tuple for each segment, in strip order.
    ``brightness`` is one 0-100 percent for every segment, or one per segment.
    The header repeats the record count as the app's capture does:
    ``E1 03 00 N 00 00 N``.
    """
    count = len(colors)
    if not 1 <= count <= 255:
        raise ValueError("segment count must be between 1 and 255")
    if isinstance(brightness, int):
        levels: Sequence[int] = [brightness] * count
    else:
        levels = brightness
        if len(levels) != count:
            raise ValueError("brightness list must have one value per segment")
    for rgb in colors:
        if len(rgb) != 3:
            raise ValueError("each segment color must be an (r, g, b) triple")
    header = bytes(
        (
            IOTBT_CMD_E1_PREFIX,
            IOTBT_CMD_E1_SEGMENT_OP,
            0x00,
            count,
            0x00,
            0x00,
            count,
        )
    )
    return header + b"".join(
        _e1_record(rgb, level, swap=swap) for rgb, level in zip(colors, levels, strict=True)
    )


def parse_symphony_config(packet: bytes) -> StripProfile | None:
    """Parse a ``get_symp_config_v2`` response.

    Layout from the app's ``wifi_dp_response.json``:
    ``{supportType} 63 {pointCount:2} {part:2} {icType} {sort} {musicPart:2} {cs}``.
    """
    for candidate, _framing in candidate_payloads(packet):
        if len(candidate) < SYMPHONY_CONFIG_RESPONSE_LENGTH or candidate[1] != 0x63:
            continue
        body = candidate[:SYMPHONY_CONFIG_RESPONSE_LENGTH]
        if not checksum_valid(body):
            continue
        point_count = int.from_bytes(body[2:4], "big")
        segment_count = int.from_bytes(body[4:6], "big")
        if not 1 <= segment_count <= 255 or point_count < segment_count:
            continue
        return StripProfile(
            point_count=point_count,
            segment_count=segment_count,
            ic_type=body[6],
            color_order=body[7],
            music_segment_count=int.from_bytes(body[8:10], "big"),
            support_type=body[0],
            raw_hex=body.hex(),
        )
    return None


def extended_e0_white(brightness: int) -> bytes:
    return extended_e0_rgb(255, 255, 255, brightness)


def extended_zone_power_off(zone: int) -> bytes:
    if zone not in (0x23, 0x24):
        raise ValueError("zone must be 0x23 or 0x24")
    return bytes((0xE0, 0x01, 0x00, zone, *([0] * 10)))


def experimental_e122_fill(
    red: int,
    green: int,
    blue: int,
    *,
    white: int = 0,
    swap: str = NO_COLOR_SWAP,
) -> bytes:
    """Build PR #544's twenty-segment uniform fill candidate."""
    red, green, blue = swap_rgb((red, green, blue), swap)
    white = clamp(white, 0, 255)
    if white and not (red or green or blue):
        record = bytes((0, 100, 0, 0, round(white * 100 / 255)))
    else:
        h, s, v = colorsys.rgb_to_hsv(
            clamp(red, 0, 255) / 255,
            clamp(green, 0, 255) / 255,
            clamp(blue, 0, 255) / 255,
        )
        record = bytes((int(h * 180), int(s * 100), int(v * 100), 0, 0))
    return bytes.fromhex("e1220000000014") + record * 20


def frame_for_transport(
    payload: bytes,
    transport: str,
    sequence: int,
    *,
    command_family: int = 0x0A,
) -> bytes:
    if transport == "raw":
        return payload
    if transport == "magichome2":
        return wrap_magichome(payload, sequence, command_family=command_family)
    if transport == "magichome2-len-plus-2":
        return wrap_magichome(
            payload,
            sequence,
            command_family=command_family,
            length_bias=2,
        )
    raise ValueError(f"unsupported transport: {transport}")


def _e1_color_record(rgb: Sequence[int], *, swap: str = NO_COLOR_SWAP) -> bytes:
    """An E1 color record whose value byte comes from the color's peak channel."""
    if len(rgb) != 3:
        raise ValueError("each color must be an (r, g, b) triple")
    peak = max(clamp(part, 0, 255) for part in rgb)
    return _e1_record(rgb, round(peak * 100 / 255), swap=swap)


def iotbt_e1_animation(
    model: int,
    colors: Sequence[Sequence[int]],
    *,
    background: Sequence[int] = (0, 0, 0),
    brightness: int = 80,
    speed: int = 50,
    density: int = 25,
    direction: int = 1,
    model_expand: int = 0,
    hsv: Sequence[Sequence[int]] | None = None,
    swap: str = NO_COLOR_SWAP,
) -> bytes:
    """Build the app's E1 01 symphony animation command.

    Format (from ``buildSymphonyCustomHEXCommand`` in app 1.6.5)::

      E1 01 00 <brightness> <model> <modelExpand> <direction> <density> <speed> 00
               <background record> <foreground count> <foreground records...>

    Records are the E1 03 ``A1 <hs hi> <hs lo> <value>`` form. Brightness,
    speed and density are 0-100; direction 1 is right and 2 is left.
    ``hsv`` replaces ``colors`` with the app's own (hue, saturation, value)
    records, so app scenes replay byte for byte.
    """
    if not 1 <= model <= 255:
        raise ValueError("model must be between 1 and 255")
    if hsv is not None:
        if not 1 <= len(hsv) <= IOTBT_ANIMATION_MAX_COLORS:
            raise ValueError(f"an animation needs 1-{IOTBT_ANIMATION_MAX_COLORS} colors")
        if any(len(record) != 3 for record in hsv):
            raise ValueError("each hsv record must be (hue, saturation, value)")
        # Scene colors arrive as hues and never were RGB, so they mirror directly.
        records = [
            _e1_hsv_record(swap_hue(hue, swap), saturation, value)
            for hue, saturation, value in hsv
        ]
    elif not 1 <= len(colors) <= IOTBT_ANIMATION_MAX_COLORS:
        raise ValueError(f"an animation needs 1-{IOTBT_ANIMATION_MAX_COLORS} colors")
    else:
        records = [_e1_color_record(rgb, swap=swap) for rgb in colors]
    header = bytes(
        (
            IOTBT_CMD_E1_PREFIX,
            IOTBT_CMD_E1_ANIMATION_OP,
            0x00,
            clamp(brightness, 0, 100),
            model,
            clamp(model_expand, 0, 255),
            clamp(direction, 0, 255),
            clamp(density, 0, 100),
            clamp(speed, 0, 100),
            0x00,
        )
    )
    return (
        header
        + _e1_color_record(background, swap=swap)
        + bytes((len(records),))
        + b"".join(records)
    )


def _pixel_record(rgb: Sequence[int], level: int, *, swap: str = NO_COLOR_SWAP) -> bytes:
    """An E1 04 point: ``00 <hue/2> <saturation> <value> 64``; ``level`` scales the value."""
    if len(rgb) != 3:
        raise ValueError("each point color must be an (r, g, b) triple")
    red, green, blue = (clamp(part, 0, 255) for part in swap_rgb(rgb, swap))
    h, s, v = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)
    hue = round(h * 360) % 360
    value = round(v * clamp(level, 0, 100))
    return bytes((0x00, hue // 2, round(s * 100) if value else 0, value, 0x64))


def iotbt_e1_pixels(
    colors: Sequence[Sequence[int]],
    *,
    mode: int = 0,
    direction: int = 1,
    density: int = 80,
    speed: int = 50,
    brightness: int = 100,
    preview: bool = False,
    swap: str = NO_COLOR_SWAP,
) -> bytes:
    """Build the app's E1 04 "Scribble" frame: one color per LED point.

    Format (captured from the app)::

      E1 04 <preview> <mode> <direction> <density> <speed> 00 <count>
            <count x (00 <hue/2> <saturation> <value> 64)>

    The app sends ``preview`` 01 while editing and 00 when it plays a saved
    drawing. Modes: 0 static, 1 flowing, 2-4 twinkling stars (strobe, twinkle,
    breathe), 5-7 stars wink (strobe, twinkle, breathe), 8 accumulate. Direction
    1 is right, 2 is left. Black points are off.
    """
    count = len(colors)
    if not 1 <= count <= 255:
        raise ValueError("a pixel frame needs 1-255 points")
    if not 0 <= mode <= 255:
        raise ValueError("mode must be between 0 and 255")
    header = bytes(
        (
            IOTBT_CMD_E1_PREFIX,
            IOTBT_CMD_E1_PIXELS_OP,
            0x01 if preview else 0x00,
            mode,
            clamp(direction, 1, 255),
            clamp(density, 0, 100),
            clamp(speed, 0, 100),
            0x00,
            count,
        )
    )
    return header + b"".join(_pixel_record(rgb, brightness, swap=swap) for rgb in colors)


def iotbt_e1_playlist(steps: Sequence[tuple[bytes, int]]) -> bytes:
    """Build the app's E1 02 playlist: the lamp cycles through E1 01 animations itself.

    Format (captured from the app)::

      E1 02 00 <count> <count x (<length> <E1 01 command> <seconds, 16-bit big endian>)>
    """
    if not 1 <= len(steps) <= IOTBT_PLAYLIST_MAX_STEPS:
        raise ValueError(f"a playlist needs 1-{IOTBT_PLAYLIST_MAX_STEPS} steps")
    body = bytearray((IOTBT_CMD_E1_PREFIX, IOTBT_CMD_E1_PLAYLIST_OP, 0x00, len(steps)))
    for command, seconds in steps:
        if command[:2] != bytes((IOTBT_CMD_E1_PREFIX, IOTBT_CMD_E1_ANIMATION_OP)):
            raise ValueError("playlist steps must be E1 01 animation commands")
        if len(command) > 255:
            raise ValueError("a playlist step is too long")
        if not 1 <= seconds <= 0xFFFF:
            raise ValueError("a playlist step lasts 1-65535 seconds")
        body += bytes((len(command),)) + command + seconds.to_bytes(2, "big")
    return bytes(body)
