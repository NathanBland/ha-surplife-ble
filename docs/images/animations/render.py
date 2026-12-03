"""Draw the README preview GIFs for the built-in segment-lamp animations.

These are illustrations of each effect on a 20-segment lamp in the default
rainbow colors, not recordings of a real lamp. Run from the repository root:

    python docs/images/animations/render.py
"""

from __future__ import annotations

import math
import random
import sys
from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from custom_components.surplife_ble.core.animations import (  # noqa: E402
    ANIMATION_NAMES,
    DEFAULT_COLORS,
)

RGB = tuple[float, float, float]
N = 20  # segments
FRAMES = 60
FRAME_MS = 70
CELL, GAP, PAD = 9, 2, 3
HEIGHT = 16
BACKGROUND = (24, 24, 28)
OFF = (44, 44, 50)
PALETTE: list[RGB] = [tuple(float(v) for v in c) for c in DEFAULT_COLORS]
NC = len(PALETTE)
BLACK: RGB = (0.0, 0.0, 0.0)
WHITE: RGB = (255.0, 255.0, 255.0)

Frame = list[RGB]


def color(k: float) -> RGB:
    return PALETTE[int(k) % NC]


def mix(a: RGB, b: RGB, k: float) -> RGB:
    k = min(max(k, 0.0), 1.0)
    return tuple(x + (y - x) * k for x, y in zip(a, b, strict=True))


def dim(c: RGB, k: float) -> RGB:
    return mix(BLACK, c, k)


def blend(k: float) -> RGB:
    """The palette as a smooth loop, 0 <= k < NC."""
    return mix(color(math.floor(k)), color(math.floor(k) + 1), k % 1)


def frac(x: float) -> float:
    return x - math.floor(x)


def pulse(x: float) -> float:
    return math.sin(math.pi * frac(x)) ** 2


def breathe(t: float) -> Frame:
    c = dim(color(t * 3), pulse(t * 3))
    return [c] * N


def alternate_breath(t: float) -> Frame:
    k = pulse(t * 2)
    a, b = color(t * 2 * 2), color(t * 2 * 2 + 3)
    return [dim(a, k) if i % 2 else dim(b, 1 - k) for i in range(N)]


def async_breathe(t: float) -> Frame:
    return [dim(color(i), pulse(t * 2 + i / 7)) for i in range(N)]


def cycle(t: float) -> Frame:
    step = int(t * N)
    return [color((i + step) // 3) for i in range(N)]


def sync_gradient(t: float) -> Frame:
    return [blend(t * NC)] * N


def async_gradient(t: float) -> Frame:
    return [blend((i / N * 2 + t) * NC % NC) for i in range(N)]


def rainbow_bridge(t: float) -> Frame:
    filled = min(t * 2, 1.0) * N
    cleared = max(t * 2 - 1, 0.0) * N
    return [blend(i / N * NC) if cleared <= i < filled else BLACK for i in range(N)]


def gradient_overlay(t: float) -> Frame:
    layer, edge = int(t * NC), frac(t * NC) * (N + 4)
    return [mix(color(layer - 1), color(layer), (edge - i) / 4) for i in range(N)]


def wave(t: float) -> Frame:
    return [
        dim(color((i + t * N * 2) // 5), 0.35 + 0.65 * pulse((i + t * N * 2) / 5))
        for i in range(N)
    ]


def _tail(head: float, length: int, paint: Callable[[int], RGB]) -> Frame:
    frame = [BLACK] * N
    for i in range(N):
        d = head - i
        if 0 <= d < length:
            frame[i] = dim(paint(int(d)), (1 - d / length) ** 1.5)
    return frame


def meteor(t: float) -> Frame:
    run = t * 3
    return _tail(frac(run) * (N + 7), 7, lambda _d: color(run))


def gradient_meteor(t: float) -> Frame:
    return _tail(frac(t * 3) * (N + 8), 8, lambda d: color(d))


def comet(t: float) -> Frame:
    frame = _tail(frac(t * 2) * (N + 12), 12, lambda _d: color(5))
    head = int(frac(t * 2) * (N + 12))
    if 0 <= head < N:
        frame[head] = WHITE
    return frame


def streamer(t: float) -> Frame:
    shift = t * 14
    frame = [BLACK] * N
    for i in range(N):
        pos = (i - shift) % 7
        if pos < 3:
            frame[i] = dim(color((i - shift) // 7), 1 - pos / 4)
    return frame


def running_water(t: float) -> Frame:
    return [blend(((i - t * N) / 3) % NC) for i in range(N)]


def chase(t: float) -> Frame:
    step = int(t * 30)
    return [color(t * 3) if (i + step) % 3 == 0 else BLACK for i in range(N)]


def horse_racing(t: float) -> Frame:
    frame = [BLACK] * N
    for lap, hue in ((1, 0), (2, 2), (3, 5)):
        head = frac(t * lap) * N
        for back in range(2):
            frame[int(head - back) % N] = dim(color(hue), 1 - back * 0.6)
    return frame


def building_blocks(t: float) -> Frame:
    blocks, size = 5, 4
    progress = t * blocks
    done, moving = int(progress), frac(progress)
    frame = [BLACK] * N
    for b in range(done):
        for i in range(size):
            frame[N - 1 - b * size - i] = color(b)
    target = N - (done + 1) * size
    start = int(moving * (target + size)) - size
    for i in range(size):
        if 0 <= start + i < N - done * size:
            frame[start + i] = color(done)
    return frame


def faster_light(t: float) -> Frame:
    frame = [BLACK] * N
    bounds = (0.0, 0.45, 0.75, 1.0)
    for run in range(3):
        if bounds[run] <= t < bounds[run + 1]:
            pos = (t - bounds[run]) / (bounds[run + 1] - bounds[run]) * N
            for back in range(3):
                if 0 <= int(pos) - back < N:
                    frame[int(pos) - back] = dim(color(run * 2), 1 - back * 0.35)
    return frame


def volcano(t: float) -> Frame:
    height = math.sin(math.pi * t) * N
    return [mix(color(0), color(2), i / N) if i < height else BLACK for i in range(N)]


def collision(t: float) -> Frame:
    frame = [BLACK] * N
    mid = (N - 1) / 2
    if t < 0.5:
        p = t / 0.5 * mid
        frame[int(p)] = color(0)
        frame[N - 1 - int(p)] = color(5)
    else:
        k = (t - 0.5) / 0.5
        spread = k * mid
        for i in range(N):
            if abs(i - mid) <= spread:
                frame[i] = dim(mix(color(0), color(5), 0.5), 1 - k)
    return frame


def fireworks(t: float) -> Frame:
    frame = [BLACK] * N
    for start, peak, hue in ((0.0, 12, 1), (0.5, 7, 4)):
        k = (t - start) / 0.5
        if not 0 <= k < 1:
            continue
        if k < 0.4:
            frame[int(k / 0.4 * peak)] = (255.0, 220.0, 160.0)
        else:
            burst = (k - 0.4) / 0.6
            for i in range(N):
                if abs(i - peak) <= burst * 7:
                    frame[i] = dim(color(hue + abs(i - peak)), (1 - burst) ** 1.2)
    return frame


def jump(t: float) -> Frame:
    return [color(t * NC)] * N


def sharp_flash(t: float) -> Frame:
    on = frac(t * 14) < 0.35
    return [color(t * NC) if on else BLACK] * N


def _stars(t: float, length: float, seed: int) -> Frame:
    rng = random.Random(seed)
    frame = [BLACK] * N
    for i in range(N):
        phase, hue = rng.random(), rng.randrange(NC)
        rate = rng.choice((1, 2))
        k = frac(t * rate + phase)
        if k < length:
            frame[i] = dim(color(hue), math.sin(math.pi * k / length))
    return frame


def twinkling_stars(t: float) -> Frame:
    return _stars(t, 0.45, 12)


def stars_wink(t: float) -> Frame:
    frame = _stars(t, 0.12, 13)
    return [WHITE if max(c) > 200 else c for c in frame]


def warning(t: float) -> Frame:
    step = int(t * 8)
    left = step % 4 < 2
    on = step % 2 == 0
    return [
        (color(0) if i < N // 2 else color(5)) if on and (i < N // 2) == left else BLACK
        for i in range(N)
    ]


def static_gradient(_t: float) -> Frame:
    return [blend(i / (N - 1) * (NC - 1)) for i in range(N)]


def static_fill(_t: float) -> Frame:
    return [color(i * NC // N) for i in range(N)]


EFFECTS: dict[str, Callable[[float], Frame]] = {
    "Breathe": breathe,
    "Alternate breath": alternate_breath,
    "Async breathe": async_breathe,
    "Cycle": cycle,
    "Sync gradient": sync_gradient,
    "Async gradient": async_gradient,
    "Rainbow bridge": rainbow_bridge,
    "Gradient overlay": gradient_overlay,
    "Wave": wave,
    "Meteor": meteor,
    "Gradient meteor": gradient_meteor,
    "Comet": comet,
    "Streamer": streamer,
    "Running water": running_water,
    "Chase": chase,
    "Horse racing": horse_racing,
    "Building blocks": building_blocks,
    "Faster light": faster_light,
    "Volcano": volcano,
    "Collision": collision,
    "Fireworks": fireworks,
    "Jump": jump,
    "Sharp flash": sharp_flash,
    "Twinkling stars": twinkling_stars,
    "Stars wink": stars_wink,
    "Warning": warning,
    "Static gradient": static_gradient,
    "Static fill": static_fill,
}


def slug(name: str) -> str:
    return name.lower().replace(" ", "-")


def draw(frame: Frame) -> Image.Image:
    width = PAD * 2 + N * CELL + (N - 1) * GAP
    image = Image.new("RGB", (width, HEIGHT), BACKGROUND)
    pen = ImageDraw.Draw(image)
    for i, c in enumerate(frame):
        rgb = tuple(int(v) for v in c)
        fill = OFF if max(rgb) < 12 else mix(OFF, c, max(c) / 255) if max(c) < 60 else rgb
        x = PAD + i * (CELL + GAP)
        pen.rounded_rectangle(
            (x, PAD, x + CELL - 1, HEIGHT - PAD - 1),
            radius=2,
            fill=tuple(int(v) for v in fill),
        )
    return image


def render(out: Path) -> None:
    assert list(EFFECTS) == ANIMATION_NAMES, "keep EFFECTS in step with ANIMATIONS"
    out.mkdir(parents=True, exist_ok=True)
    for name, effect in EFFECTS.items():
        static = effect in (static_gradient, static_fill)
        frames = [draw(effect(n / FRAMES)) for n in range(1 if static else FRAMES)]
        frames[0].save(
            out / f"{slug(name)}.gif",
            save_all=True,
            append_images=frames[1:],
            duration=FRAME_MS,
            loop=0,
            optimize=True,
        )


if __name__ == "__main__":
    render(Path(__file__).resolve().parent)
