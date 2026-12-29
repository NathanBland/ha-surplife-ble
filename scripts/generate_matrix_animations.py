"""Generate the bundled 90x12 Surplife Matrix animations deterministically."""

from __future__ import annotations

import colorsys
import io
import math
import random
from collections.abc import Callable
from pathlib import Path

from PIL import Image

from custom_components.surplife_ble.core.matrix_gif import encode_image, inspect_gif

W, H, FRAMES = 90, 12, 60
TAU = math.tau
OUT = (
    Path(__file__).resolve().parents[1] / "custom_components" / "surplife_ble" / "matrix_animations"
)
RGB = tuple[int, int, int]
Frame = list[list[RGB]]


def blank() -> Frame:
    return [[(0, 0, 0) for _ in range(W)] for _ in range(H)]


def hsv(hue: float, saturation: float, value: float) -> RGB:
    red, green, blue = colorsys.hsv_to_rgb(hue % 1.0, saturation, value)
    return round(red * 255), round(green * 255), round(blue * 255)


def lerp(a: RGB, b: RGB, amount: float) -> RGB:
    return tuple(round(left + (right - left) * amount) for left, right in zip(a, b, strict=True))  # type: ignore[return-value]


def blend(base: RGB, color: RGB, amount: float) -> RGB:
    return lerp(base, color, max(0.0, min(1.0, amount)))


def inferno(t: float) -> Frame:
    rng = random.Random(101)
    angle = TAU * t / FRAMES
    waves = [
        (rng.uniform(1.2, 2.8), rng.choice((-2, -1, 1, 2)), rng.uniform(0, TAU)) for _ in range(5)
    ]
    sparks = [
        (
            rng.uniform(8, W - 8),
            rng.uniform(0, 1),
            rng.choice((1, 2)),
            rng.uniform(-2.5, 2.5),
            rng.choice((0.0, 1.0, 2.0)),
        )
        for _ in range(18)
    ]
    frame = blank()
    for x in range(W):
        wobble = sum(math.sin(k * x + phase + cycles * angle) for k, cycles, phase in waves)
        height = 0.63 + 0.15 * wobble / len(waves)
        for y in range(H):
            up = (H - 1 - y) / (H - 1)
            flicker = 0.08 * math.sin(2.4 * x + 3.1 * y + 2 * angle)
            heat = max(0.0, height - up + flicker)
            if heat <= 0:
                continue
            value = min(1.0, heat * 1.65)
            if value < 0.22:
                color = lerp((35, 0, 0), (180, 20, 0), value / 0.22)
            elif value < 0.5:
                color = lerp((180, 20, 0), (255, 120, 0), (value - 0.22) / 0.28)
            elif value < 0.78:
                color = lerp((255, 120, 0), (255, 225, 40), (value - 0.5) / 0.28)
            else:
                color = lerp((255, 225, 40), (255, 255, 230), (value - 0.78) / 0.22)
            frame[y][x] = color
    for base_x, phase, rise, sway, spark_phase in sparks:
        progress = (phase + t / FRAMES * rise) % 1.0
        y = H - 1 - int(progress * (H + 1))
        if 0 <= y < H:
            x = round(base_x + sway * math.sin(angle * rise + spark_phase))
            if 0 <= x < W:
                frame[y][x] = blend(frame[y][x], (255, 245, 170), 1.0 - progress)
    return frame


def plasma(t: float) -> Frame:
    angle = TAU * t / FRAMES
    frame = blank()
    for y in range(H):
        for x in range(W):
            v = (
                math.sin(2 * TAU * x / W + angle)
                + math.sin(2 * TAU * y / H - 2 * angle)
                + math.sin(TAU * (x / W + y / H) * 2 + angle)
                + math.sin(math.hypot((x - W / 2) / 14, (y - H / 2) / 4) * 2.2 - angle)
            )
            hue = (v + 4) / 8
            frame[y][x] = hsv(hue, 0.82, 0.95)
    return frame


def digital_rain(t: float) -> Frame:
    rng = random.Random(202)
    frame = blank()
    columns = [
        (
            x,
            rng.uniform(0, 1),
            rng.choice((1, 1, 2)),
            rng.randint(3, 8),
        )
        for x in range(W)
        if x % 2 == 0 or rng.random() < 0.22
    ]
    for x, phase, speed, length in columns:
        progress = (phase + speed * t / FRAMES) % 1.0
        head = int(progress * (H + length)) - length
        for tail in range(length):
            y = head - tail
            if not 0 <= y < H:
                continue
            fade = 1.0 - tail / max(1, length)
            if tail == 0:
                color = (190, 255, 210)
            else:
                color = (0, round(45 + 190 * fade), round(25 + 75 * fade))
            frame[y][x] = blend(frame[y][x], color, fade)
    return frame


def warp_starfield(t: float) -> Frame:
    rng = random.Random(303)
    frame = blank()
    cx, cy = (W - 1) / 2, (H - 1) / 2
    for _ in range(78):
        angle = rng.uniform(0, TAU)
        phase = rng.uniform(0, 1)
        speed = rng.choice((1, 1, 2))
        hue = rng.uniform(0.52, 0.68)
        previous = None
        for step in (1, 0):
            depth = (phase + speed * (t - step) / FRAMES) % 1.0
            radius = depth**1.8
            x = cx + math.cos(angle) * radius * (W / 2 - 1)
            y = cy + math.sin(angle) * radius * (H / 2 - 0.5)
            current = (round(x), round(y))
            if previous is not None and current != previous:
                steps = max(abs(current[0] - previous[0]), abs(current[1] - previous[1]), 1)
                for part in range(steps + 1):
                    px = round(previous[0] + (current[0] - previous[0]) * part / steps)
                    py = round(previous[1] + (current[1] - previous[1]) * part / steps)
                    if 0 <= px < W and 0 <= py < H:
                        value = (0.25 + 0.75 * depth) * (0.35 + 0.65 * part / steps)
                        frame[py][px] = blend(frame[py][px], hsv(hue, 0.35, 1.0), value)
            previous = current
    return frame


def neon_tunnel(t: float) -> Frame:
    angle = TAU * t / FRAMES
    frame = blank()
    cx, cy = (W - 1) / 2, (H - 1) / 2
    for y in range(H):
        for x in range(W):
            dx = (x - cx) / (W / 2)
            dy = (y - cy) / (H / 2)
            radius = math.hypot(dx, dy)
            theta = math.atan2(dy, dx)
            ring = math.sin((radius * 4.5 - 2 * t / FRAMES) * TAU)
            spoke = math.sin(theta * 6 + angle)
            ring_light = max(0.0, (ring - 0.72) / 0.28)
            spoke_light = max(0.0, (spoke - 0.72) / 0.28) * 0.8
            background = lerp((10, 0, 28), (40, 0, 70), max(0.0, 1.0 - radius))
            color = blend(background, hsv(0.52, 0.9, 1.0), ring_light)
            color = blend(color, hsv(0.9, 0.9, 1.0), spoke_light)
            if ring_light > 0.5 and spoke_light > 0.4:
                color = (245, 245, 255)
            frame[y][x] = color
    return frame


def aurora(t: float) -> Frame:
    rng = random.Random(404)
    angle = TAU * t / FRAMES
    frame = blank()
    stars = [(rng.randrange(W), rng.randrange(0, 5), rng.uniform(0, TAU)) for _ in range(26)]
    for sx, sy, phase in stars:
        value = 0.3 + 0.3 * (0.5 + 0.5 * math.sin(2 * angle + phase))
        frame[sy][sx] = (round(160 * value), round(210 * value), round(255 * value))
    for x in range(W):
        curtain = (
            0.34
            + 0.17 * math.sin(2 * TAU * x / W + 2 * angle)
            + 0.10 * math.sin(3 * TAU * x / W - angle + 1.4)
        )
        for y in range(H):
            vertical = y / (H - 1)
            distance = (vertical - curtain) / 0.18
            intensity = math.exp(-0.5 * distance * distance)
            rays = 0.62 + 0.38 * math.sin(5 * TAU * x / W + 2 * angle)
            value = intensity * rays
            if value < 0.04:
                continue
            hue = 0.38 + 0.18 * vertical + 0.04 * math.sin(2 * TAU * x / W + angle)
            frame[y][x] = blend(frame[y][x], hsv(hue, 0.86, 1.0), value)
    return frame


def fireworks(t: float) -> Frame:
    rng = random.Random(505)
    frame = blank()
    for sx, sy, phase in (
        (rng.randrange(W), rng.randrange(H), rng.uniform(0, TAU)) for _ in range(34)
    ):
        value = 0.14 + 0.16 * (0.5 + 0.5 * math.sin(2 * TAU * t / FRAMES + phase))
        frame[sy][sx] = blend(frame[sy][sx], (180, 210, 255), value)
    bursts = [
        (0.00, 22, 4, 0.00),
        (0.34, 54, 3, 0.57),
        (0.67, 73, 4, 0.88),
    ]
    for offset, cx, cy, hue in bursts:
        progress = (t / FRAMES + offset) % 1.0
        if progress < 0.20:
            rise = progress / 0.20
            y = round(H - 1 - rise * (H - 1 - cy))
            frame[y][cx] = (255, 235, 190)
            if y + 1 < H:
                frame[y + 1][cx] = blend(frame[y + 1][cx], (255, 120, 40), 0.6)
            continue
        if progress > 0.78:
            continue
        age = (progress - 0.20) / 0.58
        fade = 1.0 - age
        radius = (1 - (1 - age) ** 2) * 5.8
        gravity = age * age * 3.0
        for index in range(32):
            particle_angle = TAU * index / 32 + 0.1 * (index % 3)
            size = 0.55 + 0.45 * ((index * 7) % 11) / 10
            x = cx + math.cos(particle_angle) * radius * size * 1.9
            y = cy + math.sin(particle_angle) * radius * size + gravity
            px, py = round(x), round(y)
            if 0 <= px < W and 0 <= py < H:
                color = hsv(hue + 0.12 * (index % 4), 0.7, 1.0)
                frame[py][px] = blend(frame[py][px], color, fade)
    return frame


def synthwave_grid(t: float) -> Frame:
    rng = random.Random(606)
    frame = blank()
    horizon = 5
    cx = (W - 1) / 2
    angle = TAU * t / FRAMES
    for y in range(H):
        for x in range(W):
            if y < horizon:
                frame[y][x] = lerp((12, 4, 38), (42, 8, 72), y / horizon)
            else:
                depth = y - horizon + 1
                frame[y][x] = lerp((18, 8, 42), (36, 10, 66), 1 - depth / (H - horizon))
    for sx, sy, phase in (
        (rng.randrange(W), rng.randrange(0, horizon), rng.uniform(0, TAU)) for _ in range(22)
    ):
        value = 0.45 + 0.4 * (0.5 + 0.5 * math.sin(2 * angle + phase))
        frame[sy][sx] = blend(frame[sy][sx], (220, 230, 255), value)
    sun_x, sun_y, radius = 45, 3, 4
    for y in range(horizon):
        for x in range(W):
            if math.hypot(x - sun_x, (y - sun_y) * 1.2) <= radius:
                if y in (2, 4) and abs(x - sun_x) < radius - (y - 2):
                    continue
                frame[y][x] = lerp((255, 230, 70), (255, 70, 160), y / horizon)
    phase_shift = 2 * t / FRAMES
    for y in range(horizon, H):
        depth = y - horizon + 1
        for x in range(W):
            horizontal = math.sin((depth * 1.15 - phase_shift) * TAU)
            lane = math.sin(((x - cx) / depth) * 0.52 + angle * 0 * phase_shift)
            horizontal_light = max(0.0, (horizontal - 0.78) / 0.22)
            lane_light = max(0.0, (lane - 0.84) / 0.16)
            color = frame[y][x]
            color = blend(color, hsv(0.88, 0.85, 1.0), horizontal_light * 0.85)
            color = blend(color, hsv(0.52, 0.8, 1.0), lane_light * 0.7)
            frame[y][x] = color
    return frame


def equalizer(t: float) -> Frame:
    rng = random.Random(707)
    angle = TAU * t / FRAMES
    frame = blank()
    for bar in range(18):
        phase = rng.uniform(0, TAU)
        cycles = rng.choice((1, 2, 3, 4))
        secondary = rng.uniform(0, TAU)
        shape = abs(math.sin(phase + cycles * angle))
        shape = 0.25 + 0.75 * shape
        height = max(1, min(H - 1, round(shape * (H - 1))))
        peak = min(H - 1, height + 2 + int((0.5 + 0.5 * math.sin(secondary - angle)) * 1.5))
        x0 = bar * 5
        for column in range(x0, min(x0 + 4, W)):
            for y in range(height):
                level = 1.0 - y / max(1, H - 1)
                if level > 0.62:
                    color = (0, 235, 90)
                elif level > 0.3:
                    color = (255, 210, 40)
                else:
                    color = (255, 55, 45)
                frame[H - 1 - y][column] = color
            if column == x0:
                frame[H - 1 - peak][column] = (255, 245, 230)
    return frame


def lava_lamp(t: float) -> Frame:
    rng = random.Random(808)
    angle = TAU * t / FRAMES
    blobs = [
        (
            rng.uniform(8, W - 8),
            rng.uniform(2.5, H - 2.5),
            rng.uniform(5, 10),
            rng.uniform(3, 6),
            rng.uniform(2, 5),
            rng.uniform(0, TAU),
            rng.choice((-1, 1)),
        )
        for _ in range(5)
    ]
    frame = blank()
    for y in range(H):
        for x in range(W):
            field = 0.0
            for bx, by, travel_x, travel_y, radius, phase, direction in blobs:
                cx = max(5, min(W - 6, bx + travel_x * math.sin(direction * angle + phase)))
                cy = max(2, min(H - 3, by + travel_y * math.sin(2 * angle + direction * phase)))
                dx = x - cx
                dy = (y - cy) * 1.35
                field += (radius * radius) / (dx * dx + dy * dy + 2.2)
            wax = max(0.0, min(1.0, (field - 0.55) / 0.9))
            background = lerp((18, 2, 36), (45, 5, 70), (y / (H - 1)) * 0.65)
            if wax <= 0:
                frame[y][x] = background
                continue
            if wax < 0.35:
                color = lerp((140, 15, 20), (255, 70, 10), wax / 0.35)
            elif wax < 0.7:
                color = lerp((255, 70, 10), (255, 185, 30), (wax - 0.35) / 0.35)
            else:
                color = lerp((255, 185, 30), (255, 245, 190), (wax - 0.7) / 0.3)
            frame[y][x] = blend(background, color, wax)
    return frame


def rainbow_flow(t: float) -> Frame:
    angle = TAU * t / FRAMES
    frame = blank()
    for y in range(H):
        vertical = y / (H - 1)
        for x in range(W):
            hue = x / W + 0.14 * vertical - t / FRAMES
            wave = 0.5 + 0.5 * math.sin(2 * TAU * x / W - angle + 0.6 * vertical)
            frame[y][x] = hsv(hue, 0.95, 0.82 + 0.18 * wave)
    return frame


def rainbow_wave(t: float) -> Frame:
    angle = TAU * t / FRAMES
    frame = blank()
    for x in range(W):
        wave = 0.65 * math.sin(2 * TAU * x / W - angle) + 0.35 * math.sin(
            3 * TAU * x / W + 2 * angle + 0.8
        )
        hue_center = x / W - t / FRAMES
        for y in range(H):
            vertical = (y - (H - 1) / 2) / (H / 2)
            bend = 0.12 * wave * vertical
            brightness = 0.78 + 0.22 * (0.5 + 0.5 * math.cos(TAU * vertical * 0.5 + 0.7 * wave))
            frame[y][x] = hsv(hue_center + bend, 0.9, brightness)
    return frame


def rainbow_prism(t: float) -> Frame:
    frame = blank()
    cx, cy = (W - 1) / 2, (H - 1) / 2
    for y in range(H):
        for x in range(W):
            dx = (x - cx) / (W / 2)
            dy = (y - cy) / (H / 2)
            radius = math.hypot(dx, dy)
            hue = radius * 0.72 - 2 * t / FRAMES
            pulse = 0.5 + 0.5 * math.sin(TAU * (radius * 1.3 - t / FRAMES))
            frame[y][x] = hsv(hue, 0.88, 0.65 + 0.35 * pulse)
    return frame


def rainbow_pulse(t: float) -> Frame:
    frame = blank()
    dark = (14, 4, 26)
    for y in range(H):
        vertical = y / (H - 1)
        for x in range(W):
            phase = 2 * x / W + 0.12 * vertical - 3 * t / FRAMES
            pulse = max(0.0, math.sin(TAU * phase))
            smooth = pulse * pulse * (3 - 2 * pulse)
            hue = x / W + 0.10 * vertical - t / FRAMES
            frame[y][x] = blend(dark, hsv(hue, 0.95, 1.0), smooth)
    return frame


GENERATORS: dict[str, Callable[[float], Frame]] = {
    "inferno": inferno,
    "plasma": plasma,
    "digital_rain": digital_rain,
    "warp_starfield": warp_starfield,
    "neon_tunnel": neon_tunnel,
    "aurora": aurora,
    "fireworks": fireworks,
    "synthwave_grid": synthwave_grid,
    "equalizer": equalizer,
    "lava_lamp": lava_lamp,
    "rainbow_flow": rainbow_flow,
    "rainbow_wave": rainbow_wave,
    "rainbow_prism": rainbow_prism,
    "rainbow_pulse": rainbow_pulse,
}


def save_animation(name: str, generator: Callable[[float], Frame]) -> None:
    images = []
    for index in range(FRAMES):
        frame = generator(float(index))
        image = Image.new("RGB", (W, H))
        pixels = image.load()
        for y in range(H):
            for x in range(W):
                pixels[x, y] = frame[y][x]
        images.append(image)
    source = io.BytesIO()
    images[0].save(
        source,
        format="GIF",
        save_all=True,
        append_images=images[1:],
        duration=100,
        loop=0,
        disposal=1,
    )
    output = encode_image(source.getvalue(), W, H, "stretch")
    report = inspect_gif(output, width=W, height=H)
    if report.frames != FRAMES or report.min_frame_delay_ms != 100:
        raise ValueError(f"{name}: expected 60 frames at 100ms, got {report}")
    path = OUT / f"{name}.gif"
    path.write_bytes(output)
    print(f"{name}: {report.frames} frames, {report.size_bytes} bytes")


def main() -> None:
    for name, generator in GENERATORS.items():
        save_animation(name, generator)


if __name__ == "__main__":
    main()
