"""Render the README preview GIFs from the bundled Matrix animations.

Run from the repository root:

    python docs/images/matrix-animations/render.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageSequence

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from custom_components.surplife_ble.core.matrix_animations import (  # noqa: E402
    MATRIX_ANIMATIONS,
)

ROOT = Path(__file__).resolve().parents[3]
ASSETS = ROOT / "custom_components" / "surplife_ble" / "matrix_animations"
SCALE = 3
WIDTH, HEIGHT = 90 * SCALE, 12 * SCALE


def slug(name: str) -> str:
    return name.lower().replace(" ", "-")


def render(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, filename in MATRIX_ANIMATIONS.items():
        with Image.open(ASSETS / filename) as source:
            frames = [
                frame.convert("RGB").resize((WIDTH, HEIGHT), Image.Resampling.NEAREST)
                for frame in ImageSequence.Iterator(source)
            ]
        frames[0].save(
            out / f"{slug(name)}.gif",
            save_all=True,
            append_images=frames[1:],
            duration=100,
            loop=0,
            optimize=True,
            disposal=1,
        )


if __name__ == "__main__":
    render(Path(__file__).resolve().parent)
