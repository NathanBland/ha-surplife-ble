"""Saved effects: named recipes that Home Assistant can replay on a light.

A lamp cannot report back what an app-made effect looks like, so the library keeps
what Home Assistant itself sent (or a picture file for a curtain) and replays it.

Each entry has a kind:

- ``animation``: a built-in symphony animation with its colors, speed, density,
  direction and background (the full ``E1 01`` command). Replays instantly.
- ``segments``: one color per segment (``E1 03``). Replays instantly.
- ``pixels``: a drawing with one color per LED point and its play mode
  (``E1 04``, the app's Scribble). Replays instantly.
- ``frames``: a picture or GIF for a curtain. Replaying it uploads it to the
  curtain's flash (about 30 s, and it wears the flash) unless it is already there.

This module has no Home Assistant imports; ``library.py`` stores the entries.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .animations import AnimationCommand
from .curtain_c2 import CONTROLLER_SIDES
from .pixels import PIXEL_MODES, PixelCommand
from .products import MAX_CURTAIN_FRAMES

RGB = tuple[int, int, int]

KIND_ANIMATION = "animation"
KIND_SEGMENTS = "segments"
KIND_FRAMES = "frames"
KIND_PIXELS = "pixels"
KINDS = (KIND_ANIMATION, KIND_SEGMENTS, KIND_FRAMES, KIND_PIXELS)

MAX_NAME_LENGTH = 40
MAX_ENTRIES = 100
SOURCE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp")
RESAMPLE_FILTERS = ("nearest", "box", "lanczos")

_ENTRY_ID = re.compile(r"^[0-9a-f]{32}$")


class LibraryError(ValueError):
    """A saved effect is invalid, or its name is taken."""


def _byte(value: Any, name: str, low: int = 0, high: int = 255) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise LibraryError(f"{name} must be a whole number from {low} to {high}")
    return value


def _rgb(value: Any, name: str) -> RGB:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise LibraryError(f"{name} must be three numbers from 0 to 255")
    red, green, blue = (_byte(part, name) for part in value)
    return (red, green, blue)


def _colors(value: Any, name: str, *, minimum: int, maximum: int) -> tuple[RGB, ...]:
    if not isinstance(value, (list, tuple)) or not minimum <= len(value) <= maximum:
        raise LibraryError(f"{name} must hold {minimum} to {maximum} colors")
    return tuple(_rgb(color, name) for color in value)


def animation_params(command: AnimationCommand) -> dict[str, Any]:
    """The stored form of an ``E1 01`` animation command."""
    return {
        "model": command.model,
        "model_expand": command.model_expand,
        "colors": [list(rgb) for rgb in command.colors],
        "background": list(command.background),
        "brightness": command.brightness,
        "speed": command.speed,
        "density": command.density,
        "direction": command.direction,
        "animation": command.name,
        **({"hsv": [list(record) for record in command.hsv]} if command.hsv else {}),
    }


def _hsv(value: Any) -> tuple[tuple[int, int, int], ...] | None:
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or not 1 <= len(value) <= 16:
        raise LibraryError("hsv must hold 1 to 16 records")
    records = []
    for record in value:
        if not isinstance(record, (list, tuple)) or len(record) != 3:
            raise LibraryError("each hsv record must be (hue, saturation, value)")
        records.append(
            (
                _byte(record[0], "hue", 0, 359),
                _byte(record[1], "saturation", 0, 100),
                _byte(record[2], "value", 0, 100),
            )
        )
    return tuple(records)


def animation_from_params(params: Mapping[str, Any], name: str | None = None) -> AnimationCommand:
    """Rebuild and check an animation command; ``name`` labels it as the saved effect."""
    return AnimationCommand(
        model=_byte(params.get("model"), "model"),
        model_expand=_byte(params.get("model_expand", 0), "model_expand"),
        colors=_colors(params.get("colors"), "colors", minimum=1, maximum=16),
        background=_rgb(params.get("background", (0, 0, 0)), "background"),
        brightness=_byte(params.get("brightness", 80), "brightness", 1, 100),
        speed=_byte(params.get("speed", 50), "speed", 0, 100),
        density=_byte(params.get("density", 25), "density", 0, 100),
        direction=_byte(params.get("direction", 1), "direction", 1, 255),
        name=name if name is not None else params.get("animation"),
        hsv=_hsv(params.get("hsv")),
    )


def segments_params(colors: Iterable[RGB]) -> dict[str, Any]:
    return {"colors": [list(rgb) for rgb in colors]}


def segments_from_params(params: Mapping[str, Any]) -> list[RGB]:
    return list(_colors(params.get("colors"), "colors", minimum=1, maximum=256))


def pixels_params(command: PixelCommand) -> dict[str, Any]:
    """The stored form of a pixel drawing."""
    return {
        "colors": [list(rgb) for rgb in command.colors],
        "mode": command.mode,
        "direction": command.direction,
        "density": command.density,
        "speed": command.speed,
        "brightness": command.brightness,
    }


def pixels_from_params(params: Mapping[str, Any], name: str | None = None) -> PixelCommand:
    """Rebuild and check a pixel drawing; ``name`` labels it as the saved effect."""
    return PixelCommand(
        colors=_colors(params.get("colors"), "colors", minimum=1, maximum=255),
        mode=_byte(params.get("mode", 0), "mode", 0, max(PIXEL_MODES.values())),
        direction=_byte(params.get("direction", 1), "direction", 1, 2),
        density=_byte(params.get("density", 80), "density", 0, 100),
        speed=_byte(params.get("speed", 50), "speed", 0, 100),
        brightness=_byte(params.get("brightness", 100), "brightness", 1, 100),
        name=name,
    )


@dataclass(frozen=True)
class FrameOptions:
    """How a saved picture is turned into curtain frames and played."""

    speed: int = 50
    brightness: int = 100
    mode: int = 1
    max_frames: int | None = None  # None: the curtain's grid limit
    resample: str = "box"
    controller_side: str | None = None  # None: the device's option
    flip: bool | None = None  # None: the device's option

    def to_dict(self) -> dict[str, Any]:
        return {
            "speed": self.speed,
            "brightness": self.brightness,
            "mode": self.mode,
            "max_frames": self.max_frames,
            "resample": self.resample,
            "controller_side": self.controller_side,
            "flip": self.flip,
        }

    @classmethod
    def from_dict(cls, params: Mapping[str, Any]) -> FrameOptions:
        side = params.get("controller_side")
        if side is not None and side not in CONTROLLER_SIDES:
            raise LibraryError(f"controller_side must be one of {', '.join(CONTROLLER_SIDES)}")
        flip = params.get("flip")
        if flip is not None and not isinstance(flip, bool):
            raise LibraryError("flip must be true or false")
        resample = params.get("resample", "box")
        if resample not in RESAMPLE_FILTERS:
            raise LibraryError(f"resample must be one of {', '.join(RESAMPLE_FILTERS)}")
        raw_max = params.get("max_frames")
        max_frames = (
            None
            if raw_max is None
            else _byte(raw_max, "max_frames", 1, MAX_CURTAIN_FRAMES)
        )
        return cls(
            speed=_byte(params.get("speed", 50), "speed", 1, 100),
            brightness=_byte(params.get("brightness", 100), "brightness", 1, 100),
            mode=_byte(params.get("mode", 1), "mode"),
            max_frames=max_frames,
            resample=resample,
            controller_side=side,
            flip=flip,
        )


@dataclass(frozen=True)
class LibraryEntry:
    """One saved effect. ``source`` is the picture's file name for a ``frames`` entry."""

    id: str
    name: str
    kind: str
    params: dict[str, Any] = field(default_factory=dict)
    created: str = ""
    source: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "params": self.params,
            "created": self.created,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> LibraryEntry:
        """Load and check a stored entry; raises :class:`LibraryError` if it is bad."""
        entry = cls(
            id=str(data.get("id", "")),
            name=str(data.get("name", "")),
            kind=str(data.get("kind", "")),
            params=dict(data.get("params") or {}),
            created=str(data.get("created", "")),
            source=data.get("source"),
        )
        entry.validate()
        return entry

    def validate(self) -> None:
        if not _ENTRY_ID.match(self.id):
            raise LibraryError("bad entry id")
        check_name(self.name)
        if self.kind == KIND_ANIMATION:
            animation_from_params(self.params)
        elif self.kind == KIND_SEGMENTS:
            segments_from_params(self.params)
        elif self.kind == KIND_PIXELS:
            pixels_from_params(self.params)
        elif self.kind == KIND_FRAMES:
            FrameOptions.from_dict(self.params)
            if self.source != source_file_name(self.id, self.source or ""):
                raise LibraryError("bad picture file name")
        else:
            raise LibraryError(f"unknown kind {self.kind!r}")


def check_name(name: str) -> str:
    """A cleaned-up effect name (trimmed, 1-40 printable characters)."""
    cleaned = " ".join(str(name).split())
    if not cleaned:
        raise LibraryError("the name must not be empty")
    if len(cleaned) > MAX_NAME_LENGTH:
        raise LibraryError(f"the name must be at most {MAX_NAME_LENGTH} characters")
    if not cleaned.isprintable():
        raise LibraryError("the name must not contain control characters")
    return cleaned


def check_new_name(name: str, reserved: Iterable[str], existing: Iterable[str]) -> str:
    """A cleaned-up name that clashes with no built-in effect and no other saved one.

    Names are compared without case, so "rainbow" cannot hide the "Rainbow" preset.
    """
    cleaned = check_name(name)
    folded = cleaned.casefold()
    if folded in {item.casefold() for item in reserved}:
        raise LibraryError(f"{cleaned!r} is the name of a built-in effect")
    if folded in {item.casefold() for item in existing}:
        raise LibraryError(f"a saved effect called {cleaned!r} already exists")
    return cleaned


def source_file_name(entry_id: str, original: str) -> str:
    """The library's file name for a picture: the entry id and a known extension.

    The user's file name is never used as a path, so it cannot escape the library folder.
    """
    lowered = original.lower()
    extension = next((ext for ext in SOURCE_EXTENSIONS if lowered.endswith(ext)), ".img")
    return f"{entry_id}{extension}"


def upload_digest(payloads: Iterable[bytes]) -> str:
    """A fingerprint of a curtain upload, to tell whether it is already in flash."""
    digest = hashlib.sha256()
    for payload in payloads:
        digest.update(len(payload).to_bytes(4, "big"))
        digest.update(payload)
    return digest.hexdigest()
