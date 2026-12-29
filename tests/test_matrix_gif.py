"""Tests for the device-safe Matrix GIF encoder and binary validator."""

from __future__ import annotations

import io
import random
from pathlib import Path

import pytest
from PIL import Image

from custom_components.surplife_ble.core import matrix_gif as gif
from custom_components.surplife_ble.core.matrix_animations import MATRIX_ANIMATIONS


def _encoded(image: Image.Image, image_format: str = "PNG", **kwargs: object) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=image_format, **kwargs)
    return buffer.getvalue()


def _animation_durations_ms(data: bytes) -> list[int]:
    return gif.inspect_gif(data).frame_delays_ms


def test_static_png_is_scaled_and_encoded_with_single_global_palette() -> None:
    data = _encoded(Image.new("RGB", (16, 16), (200, 10, 20)))
    for mode in ("fill", "fit", "stretch"):
        output = gif.encode_image(data, 32, 16, mode)
        report = gif.inspect_gif(output, width=32, height=16)
        assert report.ok
        assert report.width == 32 and report.height == 16
        assert report.frames == 1
        assert report.local_color_tables == 0
        assert report.global_color_table
        assert 2 << (output[10] & 7) == 128


@pytest.mark.parametrize(
    ("image_format", "kwargs"),
    [
        ("JPEG", {}),
        ("WEBP", {}),
        ("GIF", {}),
        ("PNG", {"save_all": True}),
    ],
)
def test_supported_static_and_animated_input_formats(
    image_format: str, kwargs: dict[str, object]
) -> None:
    first = Image.new("RGB", (24, 12), (255, 0, 0))
    second = Image.new("RGB", (24, 12), (0, 255, 0))
    if kwargs:
        data = _encoded(
            first,
            image_format,
            duration=120,
            loop=0,
            append_images=[second],
            **kwargs,
        )
    else:
        data = _encoded(first, image_format)
    output = gif.encode_image(data, 32, 16, "fit")
    report = gif.inspect_gif(output, width=32, height=16)
    assert report.ok
    assert report.frames >= 1


def test_animated_webp_is_accepted_when_pillow_supports_it() -> None:
    frames = [Image.new("RGB", (12, 8), color) for color in ((255, 0, 0), (0, 255, 0), (0, 0, 255))]
    data = _encoded(
        frames[0],
        "WEBP",
        save_all=True,
        append_images=frames[1:],
        duration=150,
        loop=0,
    )
    output = gif.encode_image(data, 32, 16, "fill")
    assert gif.inspect_gif(output, width=32, height=16).frames == 3


def test_fast_frames_are_slowed_to_at_least_100ms() -> None:
    frames = [Image.new("RGB", (32, 16), (index * 80, 50, 200 - index * 50)) for index in range(4)]
    buffer = io.BytesIO()
    frames[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=20,
        loop=0,
    )
    output = gif.encode_image(buffer.getvalue(), 32, 16)
    report = gif.inspect_gif(output)
    assert report.ok
    assert min(report.frame_delays_ms) >= 100


def test_over_100_frames_are_decimated_to_at_most_60_and_duration_is_preserved() -> None:
    frames = [
        Image.new("RGB", (32, 16), ((index * 17) % 256, (index * 31) % 256, 80))
        for index in range(120)
    ]
    buffer = io.BytesIO()
    frames[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=120,
        loop=0,
    )
    output = gif.encode_image(buffer.getvalue(), 32, 16)
    report = gif.inspect_gif(output)
    assert report.ok
    assert 1 < report.frames <= 60
    assert sum(report.frame_delays_ms) >= 120 * 120


def test_local_palette_input_is_reencoded_without_local_tables() -> None:
    frames = []
    for base in ((255, 0, 0), (0, 255, 0), (0, 0, 255)):
        frame = Image.new("P", (32, 16), 0)
        palette = [0, 0, 0] * 256
        palette[0:3] = list(base)
        frame.putpalette(palette)
        frames.append(frame)
    buffer = io.BytesIO()
    frames[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=150,
        loop=0,
        optimize=False,
    )
    source = buffer.getvalue()
    assert (
        gif.inspect_gif(
            source, width=32, height=16, max_bytes=None, strict=False
        ).local_color_tables
        > 0
    )
    output = gif.encode_image(source, 32, 16)
    report = gif.inspect_gif(output)
    assert report.ok
    assert report.local_color_tables == 0
    assert report.global_color_table


def test_large_noisy_animation_is_reduced_below_size_limit() -> None:
    rng = random.Random(20261228)
    raw = rng.randbytes(64 * 16 * 60 * 3)
    frames = []
    for index in range(60):
        start = index * 64 * 16 * 3
        frame = Image.frombytes("RGB", (64, 16), raw[start : start + 64 * 16 * 3])
        frames.append(frame)
    buffer = io.BytesIO()
    frames[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=150,
        loop=0,
        optimize=False,
    )
    output = gif.encode_image(buffer.getvalue(), 64, 16)
    report = gif.inspect_gif(output)
    assert report.ok
    assert report.size_bytes <= gif.MAX_BYTES
    assert report.frames <= gif.MAX_FRAMES
    assert report.local_color_tables == 0


def test_impossible_size_limit_raises_clear_value_error(monkeypatch: pytest.MonkeyPatch) -> None:
    data = _encoded(Image.new("RGB", (32, 16), (1, 2, 3)))
    monkeypatch.setattr(gif, "MAX_BYTES", 1)
    with pytest.raises(ValueError, match="52|fit|byte|size"):
        gif.encode_image(data, 32, 16)


@pytest.mark.parametrize("mode", ["crop", "", "FILL"])
def test_unknown_scale_mode_is_rejected(mode: str) -> None:
    data = _encoded(Image.new("RGB", (8, 8), (1, 2, 3)))
    with pytest.raises(ValueError, match="mode"):
        gif.encode_image(data, 32, 16, mode)  # type: ignore[arg-type]


@pytest.mark.parametrize(("width", "height"), [(0, 16), (32, 0), (256, 16)])
def test_invalid_target_dimensions_are_rejected(width: int, height: int) -> None:
    data = _encoded(Image.new("RGB", (8, 8), (1, 2, 3)))
    with pytest.raises(ValueError, match="width|height"):
        gif.encode_image(data, width, height)


def test_invalid_or_oversized_source_is_rejected() -> None:
    with pytest.raises(ValueError, match="image|GIF"):
        gif.encode_image(b"not an image", 32, 16)
    monkeypatch_data = b"x" * (gif.MAX_SOURCE_BYTES + 1)
    with pytest.raises(ValueError, match="large"):
        gif.encode_image(monkeypatch_data, 32, 16)


def test_inspect_gif_rejects_truncated_and_non_gif_data() -> None:
    for data in (b"", b"GIF89a", b"not-gif", b"GIF89a" + bytes(30)):
        with pytest.raises(ValueError):
            gif.inspect_gif(data)


def test_inspect_gif_handles_truncated_and_unknown_blocks() -> None:
    header = b"GIF89a" + (1).to_bytes(2, "little") + (1).to_bytes(2, "little") + bytes(3)
    malformed = [
        b"GIF89a" + (1).to_bytes(2, "little") + (1).to_bytes(2, "little") + b"\x80" + bytes(2),
        header + b"\x21",
        header + b"\x21\xf9\x04\x00",
        header + b"\x2c",
        header + b"\x2c" + bytes(8) + b"\x80",
        header + b"\x2c" + bytes(9),
        header + b"\x99",
        header,
    ]
    for raw in malformed:
        with pytest.raises(ValueError):
            gif.inspect_gif(raw)
    with pytest.raises(ValueError):
        gif._subblocks_end(b"\x00", 5)
    with pytest.raises(ValueError):
        gif._subblocks_end(b"\x03\x01", 0)


def test_strip_local_tables_rejects_malformed_or_different_palettes() -> None:
    header = b"GIF89a" + bytes(4)
    with pytest.raises(ValueError, match="global"):
        gif._strip_local_color_tables(header + b"\x00" + bytes(4))
    with pytest.raises(ValueError, match="truncated global"):
        gif._strip_local_color_tables(
            b"GIF89a" + (1).to_bytes(2, "little") + (1).to_bytes(2, "little") + b"\x80" + bytes(2)
        )
    global_table = bytes((1, 2, 3, 4, 5, 6))
    valid_header = (
        b"GIF89a"
        + (1).to_bytes(2, "little")
        + (1).to_bytes(2, "little")
        + b"\x80"
        + bytes(2)
        + global_table
    )
    with pytest.raises(ValueError, match="descriptor"):
        gif._strip_local_color_tables(valid_header + b"\x2c")
    with pytest.raises(ValueError, match="image data"):
        gif._strip_local_color_tables(valid_header + b"\x2c" + bytes(9))
    different = valid_header + b"\x2c" + bytes(8) + b"\x80" + bytes(6) + b"\x02\x00\x00\x3b"
    with pytest.raises(ValueError, match="differs"):
        gif._strip_local_color_tables(different)


def test_source_pixel_and_frame_limits_raise_clear_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = _encoded(Image.new("RGB", (8, 8), (1, 2, 3)))
    monkeypatch.setattr(gif, "MAX_SOURCE_PIXELS", 1)
    with pytest.raises(ValueError, match="pixels"):
        gif.encode_image(data, 32, 16)
    monkeypatch.setattr(gif, "MAX_SOURCE_PIXELS", 4096 * 4096)
    monkeypatch.setattr(gif, "MAX_SOURCE_FRAMES", 1)
    frames = [Image.new("RGB", (8, 8), (i, 2, 3)) for i in range(2)]
    buffer = io.BytesIO()
    frames[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=150,
        loop=0,
    )
    with pytest.raises(ValueError, match="frames"):
        gif.encode_image(buffer.getvalue(), 32, 16)


def test_inspect_gif_reports_all_envelope_violations_and_dimension_mismatch() -> None:
    header = (
        b"GIF89a"
        + (4).to_bytes(2, "little")
        + (2).to_bytes(2, "little")
        + b"\x80"
        + bytes(2)
        + bytes(6)
    )
    report = gif.inspect_gif(header + b"\x3b", width=5, height=3, max_bytes=1, strict=False)
    assert not report.ok
    assert report.frames == 0
    assert any("width" in item for item in report.violations)
    assert any("height" in item for item in report.violations)
    assert any("frames" in item for item in report.violations)
    no_global = (
        b"GIF89a"
        + (1).to_bytes(2, "little")
        + (1).to_bytes(2, "little")
        + b"\x00"
        + bytes(2)
        + b"\x2c"
        + bytes(8)
        + b"\x00\x00\x00\x3b"
    )
    assert not gif.inspect_gif(no_global, max_bytes=None, strict=False).global_color_table
    with pytest.raises(ValueError, match="device-safe"):
        gif.inspect_gif(header + b"\x3b")


@pytest.mark.parametrize(
    "filename",
    [
        "ambient_cyberpunk.gif",
        "cybe_glitch.gif",
        "wobble_rainbow.gif",
        "rainbow_flow.gif",
        "rainbow_wave.gif",
        "rainbow_prism.gif",
        "rainbow_pulse.gif",
        "game_of_life.gif",
        "inferno.gif",
        "plasma.gif",
        "digital_rain.gif",
        "warp_starfield.gif",
        "neon_tunnel.gif",
        "aurora.gif",
        "fireworks.gif",
        "synthwave_grid.gif",
        "equalizer.gif",
        "lava_lamp.gif",
    ],
)
def test_bundled_reference_animation_converts_to_safe_panel_gif(filename: str) -> None:
    root = Path(__file__).parents[1] / "custom_components" / "surplife_ble" / "matrix_animations"
    source = (root / filename).read_bytes()
    source_report = gif.inspect_gif(source, max_bytes=None, strict=False)
    assert (source_report.width, source_report.height) == (90, 12)
    assert source_report.global_color_table
    assert source_report.local_color_tables == 0
    assert source_report.size_bytes <= gif.MAX_BYTES
    assert 2 << (source[10] & 7) == 128
    assert source_report.frames == 60
    assert source_report.min_frame_delay_ms == 100
    output = gif.encode_image(source, 96, 16, "fill")
    report = gif.inspect_gif(output, width=96, height=16)
    assert report.ok
    assert report.frames == 60
    assert report.size_bytes <= gif.MAX_BYTES
    assert report.local_color_tables == 0
    assert 2 << (output[10] & 7) == 128
    assert set(report.frame_delays_ms) == {100}


def test_matrix_animation_catalog_matches_assets_and_readme_previews() -> None:
    root = Path(__file__).parents[1]
    assets = root / "custom_components" / "surplife_ble" / "matrix_animations"
    previews = root / "docs" / "images" / "matrix-animations"
    assert {path.name for path in assets.glob("*.gif")} == set(MATRIX_ANIMATIONS.values())
    expected_previews = {f"{name.lower().replace(' ', '-')}.gif" for name in MATRIX_ANIMATIONS}
    assert {path.name for path in previews.glob("*.gif")} == expected_previews
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert readme.count("docs/images/matrix-animations/") == len(MATRIX_ANIMATIONS)
    for preview_name in expected_previews:
        assert f"docs/images/matrix-animations/{preview_name}" in readme
        preview = gif.inspect_gif(
            (previews / preview_name).read_bytes(),
            width=270,
            height=36,
            max_bytes=None,
            strict=False,
        )
        assert (preview.width, preview.height) == (270, 36)
        assert preview.frames == 60
        assert set(preview.frame_delays_ms) == {100}


def test_inspect_gif_reports_violations_without_raising_when_not_strict() -> None:
    frames = [Image.new("RGB", (16, 8), color) for color in ((1, 2, 3), (4, 5, 6))]
    buffer = io.BytesIO()
    frames[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=20,
        loop=0,
    )
    report = gif.inspect_gif(buffer.getvalue(), width=16, height=8, strict=False)
    assert not report.ok
    assert report.min_frame_delay_ms == 20
