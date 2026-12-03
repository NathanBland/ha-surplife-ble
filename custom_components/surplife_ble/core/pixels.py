"""Pixel drawings ("Scribble" in the Surplife app): one colour per LED point.

The lamp animates the drawing itself in one of the app's modes. The bytes come
from app captures; see ``protocol.iotbt_e1_pixels``.
"""

from __future__ import annotations

from dataclasses import dataclass

RGB = tuple[int, int, int]

PIXEL_MODES: dict[str, int] = {
    "static": 0,
    "flowing": 1,
    "twinkling_stars_strobe": 2,
    "twinkling_stars_twinkle": 3,
    "twinkling_stars_breathe": 4,
    "stars_wink_strobe": 5,
    "stars_wink_twinkle": 6,
    "stars_wink_breathe": 7,
    "accumulate": 8,
}
PIXEL_MODE_NAMES = tuple(PIXEL_MODES)
DEFAULT_DENSITY = 80
DEFAULT_SPEED = 50


@dataclass(frozen=True)
class PixelCommand:
    """A drawing and how the lamp plays it. ``colors`` are stretched across the points."""

    colors: tuple[RGB, ...]
    mode: int = 0
    direction: int = 1
    density: int = DEFAULT_DENSITY
    speed: int = DEFAULT_SPEED
    brightness: int = 100  # scales each point's value, 1-100
    name: str | None = None


def stretch(colors: tuple[RGB, ...], count: int) -> tuple[RGB, ...]:
    """Spread ``colors`` evenly over ``count`` points (two colours split the strip)."""
    if not colors:
        raise ValueError("at least one colour is required")
    if len(colors) > count:
        raise ValueError(f"this lamp has {count} points; got {len(colors)} colours")
    return tuple(colors[i * len(colors) // count] for i in range(count))
