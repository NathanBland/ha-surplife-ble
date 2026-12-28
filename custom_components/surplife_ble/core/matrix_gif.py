"""Build firmware-safe GIFs for Surplife Matrix panels.

The encoder ports the safety envelope and conversion rules from
dsalaj/surplife-matrix-ble/make_gif.py (MIT, Copyright (c) 2026 Darjan Salaj).
See NOTICE.md for the full attribution.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Literal

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 52 * 1024
MAX_FRAMES = 60
MIN_FRAME_DELAY_MS = 100
MAX_SOURCE_BYTES = 5 * 1024 * 1024
MAX_SOURCE_FRAMES = 256
MAX_SOURCE_PIXELS = 4 * 1024 * 1024
SCALE_MODES = ("fill", "fit", "stretch")
ScaleMode = Literal["fill", "fit", "stretch"]
_COLOR_LADDER = (128, 64, 32, 16)
_FRAME_LADDER = (60, 40, 20, 10, 1)


@dataclass(frozen=True, slots=True)
class GifReport:
    """Measurements and firmware-envelope violations of a GIF byte stream."""

    width: int
    height: int
    global_color_table: bool
    local_color_tables: int
    frames: int
    frame_delays_ms: tuple[int, ...]
    min_frame_delay_ms: int | None
    size_bytes: int
    violations: tuple[str, ...]
    ok: bool


def _subblocks_end(data: bytes, index: int) -> int:
    while True:
        if index >= len(data):
            raise ValueError("truncated GIF sub-block")
        size = data[index]
        index += 1
        if size == 0:
            return index
        index += size
        if index > len(data):
            raise ValueError("truncated GIF sub-block data")


def inspect_gif(
    data: bytes,
    *,
    width: int | None = None,
    height: int | None = None,
    max_bytes: int | None = MAX_BYTES,
    strict: bool = True,
) -> GifReport:
    """Walk all GIF blocks and validate the known-safe firmware envelope."""
    raw = bytes(data)
    if len(raw) < 13 or raw[:6] not in (b"GIF87a", b"GIF89a"):
        raise ValueError("not a GIF file")
    image_width = int.from_bytes(raw[6:8], "little")
    image_height = int.from_bytes(raw[8:10], "little")
    packed = raw[10]
    global_table = bool(packed & 0x80)
    index = 13
    if global_table:
        index += 3 * (2 << (packed & 7))
        if index > len(raw):
            raise ValueError("truncated global GIF color table")
    local_tables = 0
    frames = 0
    delays: list[int | None] = []
    pending_delay: int | None = None
    saw_trailer = False
    while index < len(raw):
        marker = raw[index]
        if marker == 0x3B:
            saw_trailer = True
            break
        if marker == 0x21:
            if index + 2 >= len(raw):
                raise ValueError("truncated GIF extension")
            label = raw[index + 1]
            index += 2
            if label == 0xF9:
                if index >= len(raw) or raw[index] < 4 or index + 4 > len(raw):
                    raise ValueError("truncated GIF graphic control extension")
                pending_delay = raw[index + 2] | raw[index + 3] << 8
            index = _subblocks_end(raw, index)
            continue
        if marker == 0x2C:
            if index + 10 > len(raw):
                raise ValueError("truncated GIF image descriptor")
            image_packed = raw[index + 9]
            index += 10
            if image_packed & 0x80:
                local_tables += 1
                index += 3 * (2 << (image_packed & 7))
                if index > len(raw):
                    raise ValueError("truncated local GIF color table")
            frames += 1
            delays.append(pending_delay)
            pending_delay = None
            if index >= len(raw):
                raise ValueError("truncated GIF image data")
            index = _subblocks_end(raw, index + 1)
            continue
        raise ValueError(f"unknown GIF block marker {marker:#04x}")
    if not saw_trailer:
        raise ValueError("GIF trailer is missing")

    known_delays = [delay for delay in delays if delay is not None]
    delays_ms = tuple(delay * 10 for delay in known_delays)
    min_delay = min(delays_ms) if delays_ms else None
    violations: list[str] = []
    if not global_table:
        violations.append("no global color table")
    if local_tables:
        violations.append(f"{local_tables} local color table(s)")
    if not 1 <= frames <= MAX_FRAMES:
        violations.append(f"{frames} frames is outside 1-{MAX_FRAMES}")
    if frames > 1 and any(delay is None for delay in delays):
        violations.append("an animation frame has no delay")
    if any(delay < MIN_FRAME_DELAY_MS for delay in delays_ms):
        violations.append(f"a frame delay is below {MIN_FRAME_DELAY_MS} ms")
    if max_bytes is not None and len(raw) > max_bytes:
        violations.append(f"{len(raw)} bytes exceeds {max_bytes}")
    if width is not None and image_width != width:
        violations.append(f"width {image_width} does not match {width}")
    if height is not None and image_height != height:
        violations.append(f"height {image_height} does not match {height}")
    report = GifReport(
        width=image_width,
        height=image_height,
        global_color_table=global_table,
        local_color_tables=local_tables,
        frames=frames,
        frame_delays_ms=delays_ms,
        min_frame_delay_ms=min_delay,
        size_bytes=len(raw),
        violations=tuple(violations),
        ok=not violations,
    )
    if strict and violations:
        raise ValueError("GIF is outside the device-safe envelope: " + "; ".join(violations))
    return report


def _pad_global_palette(data: bytes, entries: int = 128) -> bytes:
    """Expand a smaller global table to the app's 128-entry palette size."""
    packed = data[10]
    if not packed & 0x80:
        raise ValueError("GIF has no global palette")
    current = 2 << (packed & 7)
    if current >= entries:
        return data
    table_size = 3 * current
    table_end = 13 + table_size
    if table_end > len(data):
        raise ValueError("truncated global GIF palette")
    expanded_packed = (packed & 0xF8) | (entries.bit_length() - 2)
    padding = bytes(3 * entries - table_size)
    return data[:10] + bytes((expanded_packed,)) + data[11:table_end] + padding + data[table_end:]


def _strip_local_color_tables(data: bytes) -> bytes:
    """Remove local tables only after verifying each equals the global palette."""
    packed = data[10]
    if not packed & 0x80:
        raise ValueError("GIF has no global palette")
    table_size = 3 * (2 << (packed & 7))
    global_table = data[13 : 13 + table_size]
    if len(global_table) != table_size:
        raise ValueError("truncated global GIF palette")
    output = bytearray(data[: 13 + table_size])
    index = 13 + table_size
    while index < len(data):
        marker = data[index]
        if marker == 0x21:
            start = index
            index = _subblocks_end(data, index + 2)
            output.extend(data[start:index])
            continue
        if marker == 0x2C:
            if index + 10 > len(data):
                raise ValueError("truncated GIF image descriptor")
            descriptor = bytearray(data[index : index + 10])
            image_packed = descriptor[9]
            index += 10
            if image_packed & 0x80:
                local_size = 3 * (2 << (image_packed & 7))
                local_table = data[index : index + local_size]
                if local_table != global_table[:local_size]:
                    raise ValueError("frame palette differs from the global palette")
                index += local_size
                descriptor[9] = image_packed & 0x78
            output.extend(descriptor)
            start = index
            if index >= len(data):
                raise ValueError("truncated GIF image data")
            index = _subblocks_end(data, index + 1)
            output.extend(data[start:index])
            continue
        output.extend(data[index:])
        break
    return bytes(output)


def _to_rgb(image: Image.Image) -> Image.Image:
    rgba = image.convert("RGBA")
    background = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
    background.alpha_composite(rgba)
    return background.convert("RGB")


def _scale(image: Image.Image, width: int, height: int, mode: ScaleMode) -> Image.Image:
    if mode == "fill":
        return ImageOps.fit(image, (width, height), method=Image.Resampling.LANCZOS)
    if mode == "fit":
        return ImageOps.pad(
            image,
            (width, height),
            method=Image.Resampling.LANCZOS,
            color=(0, 0, 0),
        )
    return image.resize((width, height), Image.Resampling.LANCZOS)


def _load_frames(
    data: bytes,
    width: int,
    height: int,
    mode: ScaleMode,
) -> tuple[list[Image.Image], list[int]]:
    if len(data) > MAX_SOURCE_BYTES:
        raise ValueError(f"source image is too large ({len(data)} bytes)")
    frames: list[Image.Image] = []
    durations: list[int] = []
    try:
        with Image.open(io.BytesIO(data)) as source:
            if source.width * source.height > MAX_SOURCE_PIXELS:
                raise ValueError("source image has too many pixels")
            frame_count = int(getattr(source, "n_frames", 1))
            if frame_count > MAX_SOURCE_FRAMES:
                raise ValueError(
                    f"source image has too many frames ({frame_count} > {MAX_SOURCE_FRAMES})"
                )
            for index in range(frame_count):
                source.seek(index)
                duration = source.info.get("duration", MIN_FRAME_DELAY_MS)
                try:
                    delay_ms = int(duration)
                except (TypeError, ValueError):
                    delay_ms = MIN_FRAME_DELAY_MS
                oriented = ImageOps.exif_transpose(source)
                frames.append(_scale(_to_rgb(oriented), width, height, mode))
                durations.append(max(1, delay_ms))
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, EOFError) as err:
        raise ValueError(f"cannot use source image as GIF: {err}") from err
    if not frames:
        raise ValueError("source image contains no frames")
    return frames, durations


def _sample_frames(
    frames: list[Image.Image],
    durations: list[int],
    limit: int,
) -> tuple[list[Image.Image], list[int]]:
    if len(frames) <= limit:
        return list(frames), list(durations)
    indices = [index * len(frames) // limit for index in range(limit)]
    sampled_frames: list[Image.Image] = []
    sampled_durations: list[int] = []
    for position, start in enumerate(indices):
        end = indices[position + 1] if position + 1 < len(indices) else len(frames)
        sampled_frames.append(frames[start])
        sampled_durations.append(sum(durations[start:end]))
    return sampled_frames, sampled_durations


def _encode_candidate(
    frames: list[Image.Image],
    durations: list[int],
    colors: int,
) -> bytes:
    width, height = frames[0].size
    strip = Image.new("RGB", (width, height * len(frames)))
    for index, frame in enumerate(frames):
        strip.paste(frame, (0, index * height))
    palette = strip.quantize(colors=colors, method=Image.Quantize.MEDIANCUT)
    quantized = [frame.quantize(palette=palette, dither=Image.Dither.NONE) for frame in frames]
    delays = [max(MIN_FRAME_DELAY_MS, duration) for duration in durations]
    buffer = io.BytesIO()
    if len(quantized) == 1:
        quantized[0].save(
            buffer,
            format="GIF",
            duration=delays[0],
            loop=0,
            optimize=False,
            disposal=1,
        )
    else:
        quantized[0].save(
            buffer,
            format="GIF",
            save_all=True,
            append_images=quantized[1:],
            duration=delays,
            loop=0,
            optimize=False,
            disposal=1,
        )
    stripped = _strip_local_color_tables(buffer.getvalue())
    return _pad_global_palette(stripped)


def encode_image(
    data: bytes,
    width: int,
    height: int,
    mode: ScaleMode = "fill",
) -> bytes:
    """Convert image/animation bytes to a panel-sized firmware-safe GIF."""
    if not 1 <= width <= 255 or not 1 <= height <= 255:
        raise ValueError("width and height must be between 1 and 255")
    if mode not in SCALE_MODES:
        raise ValueError(f"mode must be one of {', '.join(SCALE_MODES)}")
    frames, durations = _load_frames(data, width, height, mode)
    initial_frames, initial_durations = _sample_frames(frames, durations, MAX_FRAMES)
    counts = [count for count in _FRAME_LADDER if count <= len(initial_frames)]
    if not counts or counts[0] != len(initial_frames):
        counts.insert(0, len(initial_frames))
    seen_counts: list[int] = []
    for count in counts:
        if count in seen_counts:
            continue
        seen_counts.append(count)
        candidate_frames, candidate_durations = _sample_frames(
            initial_frames, initial_durations, count
        )
        for colors in _COLOR_LADDER:
            candidate = _encode_candidate(candidate_frames, candidate_durations, colors)
            report = inspect_gif(
                candidate,
                width=width,
                height=height,
                max_bytes=MAX_BYTES,
                strict=False,
            )
            if report.ok:
                return candidate
    raise ValueError(
        f"cannot build a safe GIF within {MAX_BYTES} bytes, {MAX_FRAMES} frames, "
        f"{MIN_FRAME_DELAY_MS} ms per frame, and a single global palette"
    )
