"""Command builders and state parser for the IOTBT curtain (product 0x00C2).

These are hardware-verified on an IOTBT437 (2026-10-17). The ``ble-rgb curtain`` commands
and the Home Assistant integration (light, Screen media player, services) both use them
through ``LightClient``. See docs/IOTBT_CURTAIN_0xC2_FINDINGS.md.
"""

from __future__ import annotations

import colorsys
import os
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, BinaryIO, NamedTuple

from .calibration import ColorCalibration
from .framing import MAGIC_MARKER, with_checksum
from .lz4_block import compress as lz4_compress

PRODUCT_ID = 0x00C2

CMD_QUERY = 0x0A
CMD_EFFECT = 0x0A
CMD_COMMAND = 0x0B
CMD_PLAY = 0x0A
CMD_UPLOAD = 0x0A

POWER_ON = 0x23
POWER_OFF = 0x24

MODE_INITIAL = 0x62
MODE_COLOR = 0x66
MODE_SCENE = 0x67
MODE_DIY = 0x74
MODE_NAMES = {
    MODE_INITIAL: "initial",
    MODE_COLOR: "color",
    MODE_SCENE: "scene",
    MODE_DIY: "diy",
}
COLOR_MODE_RGB = 0xF0
COLOR_MODE_CCT = 0x0F
COLOR_MODE_RGB_CCT = 0x5A

# Built-in effects, 1-based. The curtain has 17. IDs 18 and above are no-ops: the curtain
# keeps the last frame it showed, so they are not offered. The ids and order match the 17
# preview tiles of the app's Effect tab. The app shows no labels, so the names are our own.
EFFECT_NAMES: dict[int, str] = {
    1: "Color flash",
    2: "Rainbow diagonal",
    3: "Rainbow stripes",
    4: "Rainbow checker",
    5: "Rainbow lines",
    6: "Blue white stripes",
    7: "Purple cyan sweep",
    8: "Primary bands",
    9: "Rainbow fill",
    10: "Rainbow stack",
    11: "Rainbow stack sideways",
    12: "Ice rain",
    13: "Color gradient",
    14: "RGB noise",
    15: "Purple rain",
    16: "Red blue bounce",
    17: "Color cycle",
}
CURTAIN_EFFECT_COUNT = len(EFFECT_NAMES)
EFFECT_ANIMATION = "Animation (uploaded)"

# Play modes for `E2 09`: 0 loops all frames, 1 loops all frames (what the app sends, the
# default), 2 and above hold frame 1.
PLAY_MODE_LOOP = 0
PLAY_MODE_LOOP_APP = 1
DEFAULT_PLAY_MODE = PLAY_MODE_LOOP_APP

GRID = 20
PIXELS_PER_FRAME = GRID * GRID
BYTES_PER_FRAME = PIXELS_PER_FRAME * 2
# The device rejects a header whose total is above 102400 bytes (reply EA 01 02,
# "too big"). At 20 x 20 that is 128 frames. 128 frames (102400) is accepted and 129
# (103200) is rejected.
MAX_UPLOAD_BYTES = 102400
MAX_UPLOAD_FRAMES = MAX_UPLOAD_BYTES // BYTES_PER_FRAME
STATUS_TOO_BIG = 0x02


def max_upload_frames(width: int = GRID, height: int = GRID) -> int:
    """Maximum frames that fit in the 102,400-byte flash buffer at ``width x height``."""
    _check_range("width", width, 1, 65535)
    _check_range("height", height, 1, 65535)
    return max(1, MAX_UPLOAD_BYTES // (width * height * 2))
# Decoding limits for untrusted images: a small GIF can declare huge or very many
# frames, so both are capped before any frame is decoded.
MAX_SOURCE_PIXELS = 4096 * 4096
MAX_SOURCE_FRAMES = 1024
RGB = tuple[int, int, int]
CONTROLLER_SIDES = ("left", "right")


def _mirrored(controller_side: str, mirror: bool) -> bool:
    """Return True when image columns must be reversed (x -> 19 - x).

    The curtain has no front or back, so the controller ends up on the left or right
    depending on how it is hung. Image column x = 0 maps to the string nearest the
    controller when the controller is on the left. ``mirror`` flips the choice.
    """
    if controller_side not in CONTROLLER_SIDES:
        raise ValueError(f"controller_side must be one of {', '.join(CONTROLLER_SIDES)}")
    return (controller_side == "right") != mirror


class CurtainCommand(NamedTuple):
    """An inner payload and the command ID to put in the transport header."""

    payload: bytes
    cmd_id: int


def _check_range(name: str, value: int, low: int, high: int) -> int:
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return value


def effect_list() -> list[str]:
    """Names for the Home Assistant effect list: the uploaded animation, then the built-ins."""
    return [EFFECT_ANIMATION, *EFFECT_NAMES.values()]


def effect_id_from_name(name: str) -> int:
    """Return the effect ID for a listed name. Raises ValueError for anything else."""
    for effect_id, effect_name in EFFECT_NAMES.items():
        if name == effect_name:
            return effect_id
    raise ValueError(f"unknown curtain effect: {name!r}")


def effect_name_for_state(mode: int | None, effect_id: int | None) -> str | None:
    """Return the active effect name from EA 81 mode (byte 7) and byte 8, or None.

    Mode 0x67 is a built-in effect (byte 8 is its ID). Mode 0x74 is the uploaded
    animation. Mode 0x66 (color) and the initial mode have no effect. An effect ID
    outside 1..17 (for example 18, or 0) has no name, so it reports no effect.
    """
    if mode == MODE_DIY:
        return EFFECT_ANIMATION
    if mode == MODE_SCENE and effect_id is not None:
        return EFFECT_NAMES.get(effect_id)
    return None


def state_query() -> CurtainCommand:
    """EA 81 8A 8B, answered with a 25-byte EA 81 state notification."""
    return CurtainCommand(bytes.fromhex("ea818a8b"), CMD_QUERY)


def power(on: bool) -> CurtainCommand:
    """3B 23|24 ... 32 00 00 plus a sum8 checksum, cmdId 0x0B."""
    state = POWER_ON if on else POWER_OFF
    inner = bytes((0x3B, state, 0, 0, 0, 0, 0, 0, 0, 0x32, 0, 0))
    return CurtainCommand(with_checksum(inner), CMD_COMMAND)


def color_hsv(hue: int, saturation: int, brightness: int = 100) -> CurtainCommand:
    """3B A1 <hs_hi> <hs_lo> <bri> 00 x7 plus sum8, cmdId 0x0B.

    ``packed = (hue << 7) | saturation`` with hue 0-359 and saturation 0-100.
    The standalone 3B 01 brightness command is ignored by this device, so
    brightness is always sent together with the color.
    """
    _check_range("hue", hue, 0, 359)
    _check_range("saturation", saturation, 0, 100)
    _check_range("brightness", brightness, 0, 100)
    packed = (hue << 7) | saturation
    inner = bytes((0x3B, 0xA1, packed >> 8, packed & 0xFF, brightness, 0, 0, 0, 0, 0, 0, 0))
    return CurtainCommand(with_checksum(inner), CMD_COMMAND)


def color_rgb(
    red: int,
    green: int,
    blue: int,
    brightness: int = 100,
    calibration: ColorCalibration | None = None,
) -> CurtainCommand:
    """Convert RGB to hue/saturation, then send it like :func:`color_hsv`.

    The value component of the RGB color is ignored. ``brightness`` (0-100)
    sets the brightness. The lamp is RGB-only: white is saturation 0. An optional
    ``calibration`` adjusts the RGB color first (see :mod:`.calibration`).
    """
    _check_range("red", red, 0, 255)
    _check_range("green", green, 0, 255)
    _check_range("blue", blue, 0, 255)
    if calibration is not None:
        red, green, blue = calibration.apply(red, green, blue)
    h, s, _v = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)
    return color_hsv(round(h * 360) % 360, round(s * 100), brightness)


def effect(
    effect_id: int,
    speed: int = 50,
    brightness: int = 100,
    *,
    preview: bool = False,
) -> CurtainCommand:
    """E0 02 <preview> <effect> <speed> <bright>, no checksum, cmdId 0x0A.

    Valid IDs are 1..17 (see EFFECT_NAMES). IDs 18 and above are no-ops on the device.
    """
    _check_range("effect_id", effect_id, 0, 255)
    _check_range("speed", speed, 0, 100)
    _check_range("brightness", brightness, 0, 100)
    inner = bytes((0xE0, 0x02, 0x01 if preview else 0x00, effect_id, speed, brightness))
    return CurtainCommand(inner, CMD_EFFECT)


@dataclass(frozen=True, slots=True)
class CurtainState:
    """Decoded EA 81 state. Color and brightness are not reported by the device."""

    power: bool | None
    mode: int
    effect: int | None
    speed: int | None
    product_id: int
    led_version: int
    raw: bytes
    byte8: int = 0
    byte9: int = 0
    color_mode: int | None = None
    led_count: int | None = None
    flash_version: int | None = None

    @property
    def mode_name(self) -> str:
        return MODE_NAMES.get(self.mode, "unknown")

    def to_dict(self) -> dict[str, Any]:
        return {
            "power": self.power,
            "mode": f"0x{self.mode:02x}",
            "mode_name": self.mode_name,
            "effect": self.effect,
            "speed": self.speed,
            "play_mode": self.byte8 if self.mode == MODE_DIY else None,
            "byte8": self.byte8,
            "byte9": self.byte9,
            "product_id": f"0x{self.product_id:04x}",
            "led_version": self.led_version,
            "color_mode": f"0x{self.color_mode:02x}" if self.color_mode is not None else None,
            "led_count": self.led_count,
            "flash_version": self.flash_version,
            "raw_hex": self.raw.hex(),
        }


def extract_state_frame(packet: bytes) -> bytes | None:
    """Return the EA 81 body from a bare or transport-wrapped notification.

    Pushed notifications use ctrl 0x04 and cmd 0x15/0x16. The cmd byte is
    ignored: the body is always the state.
    """
    if packet[:2] == b"\xea\x81":
        return packet
    if len(packet) >= 10 and packet[2:4] == MAGIC_MARKER and packet[8:10] == b"\xea\x81":
        return packet[8:]
    return None


def parse_state(packet: bytes) -> CurtainState | None:
    """Decode a curtain EA 81 state, or return None if it is not one.

    - byte 6: power (0x23 on, 0x24 off)
    - byte 7: mode (0x62 initial, 0x66 after a color command, 0x67 scene, 0x74 DIY
      playback of an uploaded animation)
    - bytes 8-9: effect ID and speed in scene mode, play mode argument and speed in DIY
      mode. Both are also returned unchanged as ``byte8`` and ``byte9``.
    """
    body = extract_state_frame(packet)
    if body is None or len(body) < 10:
        return None
    power_byte = body[6]
    power_state = True if power_byte == POWER_ON else False if power_byte == POWER_OFF else None
    in_scene = body[7] == MODE_SCENE
    has_speed = body[7] in (MODE_SCENE, MODE_DIY)
    color_mode = (
        body[10]
        if len(body) > 10
        and body[10] in (COLOR_MODE_RGB, COLOR_MODE_CCT, COLOR_MODE_RGB_CCT)
        else None
    )
    led_count = int.from_bytes(body[17:19], "big") if len(body) >= 19 else None
    flash_version = body[22] if len(body) > 22 else None
    return CurtainState(
        power=power_state,
        mode=body[7],
        effect=body[8] if in_scene else None,
        speed=body[9] if has_speed else None,
        product_id=body[3] << 8 | body[4],
        led_version=body[5],
        raw=body,
        byte8=body[8],
        byte9=body[9],
        color_mode=color_mode,
        led_count=led_count,
        flash_version=flash_version,
    )


# ---------------------------------------------------------------------------
# Images and animations: BLE file upload (EA 01..04) and DIY playback (E2 09)
#
# Hardware-verified on an IOTBT437 (20 x 20) on 2026-10-17. The upload is stored
# in flash and survives power cycles. See docs/IOTBT_CURTAIN_0xC2_FINDINGS.md.
# ---------------------------------------------------------------------------


def pixel_hsv16(red: int, green: int, blue: int) -> int:
    """Pack an RGB color into the 16-bit HSV pixel the curtain stores.

    ``(H << 9) | (S << 5) | V`` with H = hue * 120 // 360 (7 bits), S = sat * 15 // 100
    (4 bits) and V = val * 31 // 100 (5 bits). Hue is whole degrees, saturation and
    value are whole percent. Red is ``0x01FF``, green ``0x51FF``, blue ``0xA1FF``
    and black ``0x0000``.
    """
    _check_range("red", red, 0, 255)
    _check_range("green", green, 0, 255)
    _check_range("blue", blue, 0, 255)
    h, s, v = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)
    hue, sat, val = round(h * 360) % 360, round(s * 100), round(v * 100)
    hue_bits, sat_bits, val_bits = hue * 120 // 360, sat * 15 // 100, val * 31 // 100
    return ((hue_bits & 0x7F) << 9) | ((sat_bits & 0x0F) << 5) | (val_bits & 0x1F)


def pixel_index(
    x: int,
    y: int,
    *,
    controller_side: str = "left",
    mirror: bool = False,
    flip: bool = False,
    width: int = GRID,
    height: int = GRID,
) -> int:
    """Return the buffer index of image pixel (x, y).

    The strings hang vertically. Index = column * height + row. Row 0 is the TOP of a
    string and the index runs down it. Column 0 is the string nearest the controller.
    The order is not serpentine. In the image, y = 0 is the top.

    ``controller_side`` says where the controller box hangs when the image is viewed.
    With ``"left"`` (the default) image column x = 0 is the controller-side string. With
    ``"right"`` the columns are reversed (x -> width - 1 - x), so x = width - 1 is the
    controller-side string. ``mirror`` flips that choice (an alias for switching the
    side). ``flip`` maps y to height - 1 - y.
    """
    _check_range("x", x, 0, width - 1)
    _check_range("y", y, 0, height - 1)
    column = width - 1 - x if _mirrored(controller_side, mirror) else x
    row = height - 1 - y if flip else y
    return column * height + row


def image_to_frame(
    pixels: Sequence[RGB],
    *,
    controller_side: str = "left",
    mirror: bool = False,
    flip: bool = False,
    width: int = GRID,
    height: int = GRID,
) -> list[RGB]:
    """Map row-major image pixels (index ``y * width + x``) to buffer order.

    See :func:`pixel_index` for ``controller_side``, ``mirror`` and ``flip``.
    """
    expected = width * height
    if len(pixels) != expected:
        raise ValueError(f"an image frame needs {expected} pixels, got {len(pixels)}")
    frame: list[RGB] = [(0, 0, 0)] * expected
    for y in range(height):
        for x in range(width):
            index = pixel_index(
                x,
                y,
                controller_side=controller_side,
                mirror=mirror,
                flip=flip,
                width=width,
                height=height,
            )
            frame[index] = pixels[y * width + x]
    return frame


def frame_to_image(
    frame: Sequence[RGB],
    *,
    controller_side: str = "left",
    mirror: bool = False,
    flip: bool = False,
    width: int = GRID,
    height: int = GRID,
) -> list[RGB]:
    """Invert :func:`image_to_frame`: buffer-order pixels back to row-major image pixels."""
    expected = width * height
    if len(frame) != expected:
        raise ValueError(f"a frame needs {expected} pixels, got {len(frame)}")
    return [
        frame[
            pixel_index(
                x,
                y,
                controller_side=controller_side,
                mirror=mirror,
                flip=flip,
                width=width,
                height=height,
            )
        ]
        for y in range(height)
        for x in range(width)
    ]


def render_preview_png(
    pixels: Sequence[RGB], scale: int = 10, *, width: int = GRID, height: int = GRID
) -> bytes:
    """Render row-major pixels as a PNG, scaled up with nearest-neighbor."""
    expected = width * height
    if len(pixels) != expected:
        raise ValueError(f"a preview needs {expected} pixels, got {len(pixels)}")
    try:
        import io

        from PIL import Image
    except ImportError as err:
        raise RuntimeError("Pillow is required to render a preview") from err
    image = Image.frombytes("RGB", (width, height), bytes(c for pixel in pixels for c in pixel))
    image = image.resize((width * scale, height * scale), Image.Resampling.NEAREST)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def solid_frame(color: RGB, *, width: int = GRID, height: int = GRID) -> list[RGB]:
    """A frame with every pixel set to ``color`` (buffer order does not matter)."""
    return [color] * (width * height)


def frame_blob(
    pixels: Sequence[RGB],
    calibration: ColorCalibration | None = None,
    *,
    expected_pixels: int | None = None,
) -> bytes:
    """Pack buffer-order pixels into a big-endian 16-bit HSV blob.

    An optional ``calibration`` adjusts every pixel before the coarse HSV conversion.
    """
    expected = PIXELS_PER_FRAME if expected_pixels is None else expected_pixels
    if len(pixels) != expected:
        raise ValueError(f"a frame needs {expected} pixels, got {len(pixels)}")
    if calibration is None or calibration.is_identity:
        return b"".join(pixel_hsv16(*pixel).to_bytes(2, "big") for pixel in pixels)
    cache: dict[RGB, bytes] = {}
    out = bytearray()
    for pixel in pixels:
        packed = cache.get(pixel)
        if packed is None:
            packed = pixel_hsv16(*calibration.apply(*pixel)).to_bytes(2, "big")
            cache[pixel] = packed
        out += packed
    return bytes(out)


def lz4_block(blob: bytes) -> bytes:
    """Compress with a raw LZ4 block (no frame header, no size prefix)."""
    return lz4_compress(blob)


class CurtainUploadError(RuntimeError):
    """The device rejected an upload step or did not answer it."""


class UploadStep(NamedTuple):
    """One upload payload. ``acked`` steps get a device reply the caller must wait for.

    Every step of :func:`build_upload` is acked, content frames included. The reply is the
    flow control: the next step is only sent after it arrives.
    """

    name: str
    payload: bytes
    acked: bool


def upload_header(frame_count: int, *, bytes_per_frame: int = BYTES_PER_FRAME) -> bytes:
    """``EA 01 01 <u32 total bytes> 00 x16 <u16 frames> 00 x15`` (40 bytes).

    ``total`` is ``bytes_per_frame * frames`` (800 at 20 x 20), not the pixel count. The
    device answers ``EA 01 02`` if it is above 102400.
    """
    total = bytes_per_frame * frame_count
    return (
        bytes((0xEA, 0x01, 0x01))
        + total.to_bytes(4, "big")
        + bytes(16)
        + frame_count.to_bytes(2, "big")
        + bytes(15)
    )


def upload_address(block_lengths: Sequence[int]) -> bytes:
    """``EA 02`` and per frame ``<u32 BE offset> <u16 BE compressed length>``.

    Entries are 6 bytes with NO padding. The offset is the sum of the earlier lengths.
    Using 8-byte entries (two extra zero bytes) makes the controller reboot when
    playback reaches frame 3.
    """
    address = bytearray((0xEA, 0x02))
    offset = 0
    for length in block_lengths:
        address += offset.to_bytes(4, "big") + length.to_bytes(2, "big")
        offset += length
    return bytes(address)


def build_upload(
    frames: Sequence[Sequence[RGB]],
    calibration: ColorCalibration | None = None,
    *,
    width: int = GRID,
    height: int = GRID,
) -> list[UploadStep]:
    """Build the header, address, content and end payloads for an upload.

    Every frame is a list of ``width * height`` buffer-order pixels and is compressed
    separately. All payloads are sent with cmdId 0x0A. At most
    ``MAX_UPLOAD_BYTES // (width * height * 2)`` frames fit in the device (128 at 20 x 20).
    An optional ``calibration`` adjusts the pixel colors first.
    """
    pixels_per_frame = width * height
    bytes_per_frame = pixels_per_frame * 2
    max_frames = max_upload_frames(width, height)
    if not 1 <= len(frames) <= max_frames:
        raise ValueError(
            f"an upload needs 1 to {max_frames} frames "
            f"({MAX_UPLOAD_BYTES} bytes at {width}x{height}), got {len(frames)}"
        )
    blocks = [
        lz4_block(frame_blob(frame, calibration, expected_pixels=pixels_per_frame))
        for frame in frames
    ]
    steps = [
        UploadStep(
            "header",
            upload_header(len(blocks), bytes_per_frame=bytes_per_frame),
            True,
        ),
        UploadStep("address", upload_address([len(block) for block in blocks]), True),
    ]
    for index, block in enumerate(blocks, 1):
        payload = bytes((0xEA, 0x03)) + index.to_bytes(2, "big") + block
        steps.append(UploadStep(f"content {index}", payload, True))
    steps.append(UploadStep("end", bytes((0xEA, 0x04, 0x00)), True))
    return steps


@dataclass(frozen=True, slots=True)
class UploadReply:
    """A device reply to an upload step: ``EA 01|02|04 <status>`` or ``EA 03 <idx16> <status>``."""

    step: int
    status: int
    index: int | None = None

    @property
    def ok(self) -> bool:
        return self.status == 0


def parse_upload_reply(packet: bytes) -> UploadReply | None:
    """Decode an upload acknowledgment from a bare or transport-wrapped notification.

    Replies arrive as normal notifications (ctrl 0x04, cmd 0x15). The body is the
    payload. Status 0 means ok. Anything else, including state frames, gives None
    unless it is an EA 01..04 reply.
    """
    body = packet
    if len(packet) >= 8 and packet[2:4] == MAGIC_MARKER:
        length = max(packet[6] - 1, 0)
        body = packet[8 : 8 + length]
    if len(body) < 3 or body[0] != 0xEA or body[1] not in (1, 2, 3, 4):
        return None
    step = body[1]
    if step == 3:
        if len(body) < 5:
            return None
        return UploadReply(step, body[4], int.from_bytes(body[2:4], "big"))
    return UploadReply(step, body[2])


def check_upload_reply(reply: UploadReply) -> None:
    """Raise :class:`CurtainUploadError` unless the reply status is 0 (ok)."""
    if reply.ok:
        return
    suffix = f" (frame {reply.index})" if reply.index is not None else ""
    if reply.status == STATUS_TOO_BIG:
        raise CurtainUploadError(
            f"device rejected upload step EA {reply.step:02x}{suffix}: status 0x02, "
            f"too big for device memory (at most {MAX_UPLOAD_FRAMES} frames "
            f"of 20x20, {MAX_UPLOAD_BYTES} bytes)"
        )
    raise CurtainUploadError(
        f"device rejected upload step EA {reply.step:02x}{suffix}: status {reply.status:#04x}"
    )


def play(mode: int = 1, speed: int = 50, brightness: int = 100) -> CurtainCommand:
    """E2 09 <mode> <speed 0-100> <brightness 0-100> 00, cmdId 0x0A.

    Mode 1 loops all frames at a constant rate; it is what the Surplife app sends
    (``E2 09 01 <speed> <bright> 00``). Mode 0 also loops all frames. Mode 2 and up
    hold frame 1. Speed 0-10 is about 5 s per frame,
    50 about 0.5-1 s per frame and 100 very fast. The device pushes an EA 81 state with
    mode 0x74, byte 8 = mode and byte 9 = speed. The last play command is restored at
    boot.
    """
    _check_range("mode", mode, 0, 255)
    _check_range("speed", speed, 0, 100)
    _check_range("brightness", brightness, 0, 100)
    return CurtainCommand(bytes((0xE2, 0x09, mode, speed, brightness, 0x00)), CMD_PLAY)


def size_inquiry() -> CurtainCommand:
    """``E2 31`` query for the curtain's dynamic pixel matrix dimensions."""
    return CurtainCommand(bytes((0xE2, 0x31)), CMD_PLAY)


def size_set(width: int, height: int, total_pixels: int | None = None) -> CurtainCommand:
    """``E2 32 <w16> <h16> <total32>`` configure dynamic curtain matrix dimensions."""
    _check_range("width", width, 1, 65535)
    _check_range("height", height, 1, 65535)
    total = width * height if total_pixels is None else total_pixels
    _check_range("total_pixels", total, 1, 0xFFFFFFFF)
    payload = (
        bytes((0xE2, 0x32))
        + width.to_bytes(2, "big")
        + height.to_bytes(2, "big")
        + total.to_bytes(4, "big")
    )
    return CurtainCommand(payload, CMD_PLAY)


def reversal(reversed_screen: bool) -> CurtainCommand:
    """``E2 03 00 <00|01>`` flip/reverse curtain orientation (0x01 = non-reversed/normal)."""
    return CurtainCommand(
        bytes((0xE2, 0x03, 0x00, 0x00 if reversed_screen else 0x01)), CMD_PLAY
    )


def frame_number(frame_count: int) -> CurtainCommand:
    """``E2 07 <frame_count>`` set total frames for non-flash RAM upload (174, 179)."""
    _check_range("frame_count", frame_count, 1, 255)
    return CurtainCommand(bytes((0xE2, 0x07, frame_count)), CMD_UPLOAD)


def frame_data(
    frame_index: int,
    pixels: Sequence[RGB],
    calibration: ColorCalibration | None = None,
    *,
    expected_pixels: int | None = None,
) -> CurtainCommand:
    """``E2 08 <1-based frame_index> <HSV16 pixels...>`` for non-flash RAM upload."""
    _check_range("frame_index", frame_index, 1, 255)
    payload = bytes((0xE2, 0x08, frame_index)) + frame_blob(
        pixels, calibration, expected_pixels=expected_pixels
    )
    return CurtainCommand(payload, CMD_UPLOAD)


def build_ram_upload(
    frames: Sequence[Sequence[RGB]],
    calibration: ColorCalibration | None = None,
    *,
    width: int = GRID,
    height: int = GRID,
) -> list[UploadStep]:
    """Build unacked ``E2 07`` + ``E2 08`` steps for non-flash ``curtainLightE2`` (174, 179)."""
    if not 1 <= len(frames) <= 255:
        raise ValueError(f"a RAM upload needs 1 to 255 frames, got {len(frames)}")
    expected_pixels = width * height
    steps = [UploadStep("frame_count", frame_number(len(frames)).payload, False)]
    for index, frame in enumerate(frames, 1):
        steps.append(
            UploadStep(
                f"frame {index}",
                frame_data(index, frame, calibration, expected_pixels=expected_pixels).payload,
                False,
            )
        )
    return steps


def photo_gallery(
    gallery_id: int,
    *,
    mode: int = 1,
    speed: int = 50,
    brightness: int = 100,
    preview: bool = False,
    play_now: bool = True,
) -> CurtainCommand:
    """``E2 01`` select/play a built-in photo gallery item (v1 8-bit ID)."""
    _check_range("gallery_id", gallery_id, 0, 255)
    _check_range("mode", mode, 0, 255)
    _check_range("speed", speed, 0, 100)
    _check_range("brightness", brightness, 0, 100)
    payload = bytes(
        (
            0xE2,
            0x01,
            0x01 if preview else 0x00,
            0x01 if play_now else 0x00,
            gallery_id,
            mode,
            speed,
            brightness,
        )
    )
    return CurtainCommand(payload, CMD_PLAY)


def photo_gallery_v2(
    gallery_id: int,
    *,
    mode: int = 1,
    speed: int = 50,
    brightness: int = 100,
    extra: int = 0,
    preview: bool = False,
) -> CurtainCommand:
    """``E2 1A`` select/play a built-in photo gallery item (v2 16-bit ID)."""
    _check_range("gallery_id", gallery_id, 0, 65535)
    _check_range("mode", mode, 0, 255)
    _check_range("speed", speed, 0, 100)
    _check_range("brightness", brightness, 0, 100)
    _check_range("extra", extra, 0, 255)
    payload = (
        bytes((0xE2, 0x1A, 0x01 if preview else 0x00, mode))
        + gallery_id.to_bytes(2, "big")
        + bytes((speed, brightness, extra))
    )
    return CurtainCommand(payload, CMD_PLAY)


def gallery_swiper(gallery_ids: Sequence[int], duration: int) -> CurtainCommand:
    """``E2 0F 00 <duration> <count> <id8...>`` cycle built-in gallery items (v1)."""
    if not 1 <= len(gallery_ids) <= 255:
        raise ValueError(f"gallery_ids must have 1 to 255 items, got {len(gallery_ids)}")
    _check_range("duration", duration, 0, 255)
    for gid in gallery_ids:
        _check_range("gallery_id", gid, 0, 255)
    return CurtainCommand(
        bytes((0xE2, 0x0F, 0x00, duration, len(gallery_ids), *gallery_ids)), CMD_PLAY
    )


def gallery_swiper_v2(gallery_ids: Sequence[int], duration: int) -> CurtainCommand:
    """``E2 19 00 <duration> <count> <id16...>`` cycle built-in gallery items (v2)."""
    if not 1 <= len(gallery_ids) <= 255:
        raise ValueError(f"gallery_ids must have 1 to 255 items, got {len(gallery_ids)}")
    _check_range("duration", duration, 0, 255)
    encoded_ids = bytearray()
    for gid in gallery_ids:
        _check_range("gallery_id", gid, 0, 65535)
        encoded_ids += gid.to_bytes(2, "big")
    return CurtainCommand(
        bytes((0xE2, 0x19, 0x00, duration, len(gallery_ids))) + bytes(encoded_ids), CMD_PLAY
    )


def tree_top_light_color(
    hue: int,
    saturation: int,
    brightness: int = 100,
    *,
    mode: int = 0,
    white_temp: int = 0,
    white_brightness: int = 0,
) -> CurtainCommand:
    """``E2 18 <mode> <hs_hi> <hs_lo> <bright> <white_temp> <white_bright>`` tree-top star."""
    _check_range("mode", mode, 0, 255)
    _check_range("hue", hue, 0, 359)
    _check_range("saturation", saturation, 0, 100)
    _check_range("brightness", brightness, 0, 100)
    _check_range("white_temp", white_temp, 0, 100)
    _check_range("white_brightness", white_brightness, 0, 100)
    packed = ((hue & 0x1FF) << 7) | (saturation & 0x7F)
    return CurtainCommand(
        bytes(
            (0xE2, 0x18, mode, packed >> 8, packed & 0xFF, brightness, white_temp, white_brightness)
        ),
        CMD_PLAY,
    )


class ImageFrames(NamedTuple):
    frames: list[list[RGB]]  # buffer-order frames, already mapped
    total: int  # frames found in the file before truncation


def load_image_frames(
    path: str | os.PathLike[str] | BinaryIO,
    *,
    resample: str = "box",
    max_frames: int = 60,
    controller_side: str = "left",
    mirror: bool = False,
    flip: bool = False,
    count_all: bool = True,
    width: int = GRID,
    height: int = GRID,
) -> ImageFrames:
    """Read every frame of a PNG, JPEG, GIF or WebP file as buffer-order ``width x height`` frames.

    ``path`` is a file name or a binary file object. Frames are composited on black,
    converted to RGB and resized to ``width x height`` (stretched). ``resample`` is
    nearest, box or lanczos. The device shows every frame for the same time, so an
    animation frame that lasts N times the shortest frame duration is repeated N times. At
    most ``max_frames`` frames are kept. ``controller_side``, ``mirror`` and ``flip`` are
    described in :func:`pixel_index`. With ``count_all=False`` decoding stops one frame
    after ``max_frames``, so ``total`` is then only a lower bound (``max_frames + 1``
    means "more than ``max_frames``").
    """
    try:
        from PIL import Image
    except ImportError as err:
        raise RuntimeError(
            "Pillow is required for --image: pip install 'surplife-ble[curtain]'"
        ) from err
    filters = {
        "nearest": Image.Resampling.NEAREST,
        "box": Image.Resampling.BOX,
        "lanczos": Image.Resampling.LANCZOS,
    }
    if resample not in filters:
        raise ValueError(f"resample must be one of {', '.join(filters)}")
    _mirrored(controller_side, mirror)  # validate early
    if max_frames < 1:
        raise ValueError("max_frames must be at least 1")
    frames: list[list[RGB]] = []
    total = 0
    try:
        opened = Image.open(path)
    except (OSError, ValueError) as err:  # includes UnidentifiedImageError
        raise ValueError(f"not a readable image: {err}") from err
    with opened as image:
        source_width, source_height = image.size
        if source_width * source_height > MAX_SOURCE_PIXELS:
            raise ValueError(
                f"the image is too large ({source_width} x {source_height}); "
                f"at most {MAX_SOURCE_PIXELS} pixels per frame"
            )
        n_frames = getattr(image, "n_frames", 1)
        if n_frames > MAX_SOURCE_FRAMES:
            raise ValueError(
                f"the image has too many frames ({n_frames}); at most {MAX_SOURCE_FRAMES}"
            )
        # Each source frame is shrunk to width x height as soon as it is decoded, so no
        # full-size copies are kept. Durations are collected first: the curtain shows
        # every frame for the same time, so a frame that lasts N times the shortest frame
        # duration is repeated N times.
        durations = []
        for index in range(n_frames):
            image.seek(index)
            durations.append(image.info.get("duration") or 0)
        known = [d for d in durations if d > 0]
        base = min(known) if known else 0
        for index, duration in enumerate(durations):
            repeats = max(1, round(duration / base)) if base and duration else 1
            if len(frames) >= max_frames:
                total += repeats
                if count_all:
                    continue
                break
            image.seek(index)
            rgba = image.convert("RGBA")
            background = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
            rgb = Image.alpha_composite(background, rgba).convert("RGB")
            small = rgb.resize((width, height), filters[resample])
            del rgba, background, rgb
            data = small.tobytes()
            pixels = [(data[i], data[i + 1], data[i + 2]) for i in range(0, len(data), 3)]
            frame = image_to_frame(
                pixels,
                controller_side=controller_side,
                mirror=mirror,
                flip=flip,
                width=width,
                height=height,
            )
            for _ in range(repeats):
                total += 1
                if len(frames) < max_frames:
                    frames.append(frame)
    if not frames:
        raise ValueError("the image contains no frames")
    return ImageFrames(frames, total)
