"""IOTBT Bethlehem star (EA 81 product 2, LED version 7): color and built-in shows (#18)."""

from __future__ import annotations

import pytest

from custom_components.surplife_ble.core.protocol import IOTBT_ANIMATION_MODELS, iotbt_3b_hsv
from custom_components.surplife_ble.core.star_shows import (
    SHOW_COMMAND_FAMILY,
    SHOW_NAMES,
    SHOWS,
    _swap_record_hue,
    show_command,
    show_effect,
)


@pytest.mark.parametrize(
    ("rgb", "expected"),
    [
        # Sent to the star from Home Assistant; the star reported the color back.
        ((255, 0, 0), "3ba10064640000000000000000"),
        ((0, 255, 0), "3ba13c64640000000000000000"),
        ((0, 0, 255), "3ba17864640000000000000000"),
    ],
)
def test_star_color_command(rgb: tuple[int, int, int], expected: str) -> None:
    assert iotbt_3b_hsv(*rgb, 100).hex() == expected


def test_star_white_is_saturation_zero() -> None:
    assert iotbt_3b_hsv(255, 255, 255, 50).hex() == "3ba10000320000000000000000"


def test_show_table_matches_the_app() -> None:
    assert len(SHOWS) == 101
    assert SHOW_NAMES[0] == "Tipsy"
    assert "Christmas 1" in SHOWS
    assert SHOW_COMMAND_FAMILY == 0x0A


@pytest.mark.parametrize("name", SHOW_NAMES)
def test_every_show_is_a_well_formed_e1_21(name: str) -> None:
    payload = bytes.fromhex(SHOWS[name])
    assert payload[:2] == b"\xe1\x21"
    count = payload[15]
    assert 1 <= count <= 8
    assert len(payload) == 16 + 5 * count


def test_show_brightness_override() -> None:
    assert show_command("Christmas 1")[3] == 100
    assert show_command("Christmas 1", 40)[3] == 40
    assert show_command("Christmas 1", 0)[3] == 1
    assert show_command("Christmas 1", 40)[4:] == show_command("Christmas 1")[4:]


def test_every_show_reads_back_as_playing() -> None:
    """The state parser only reports an animation for effect numbers it knows.

    A show whose number falls outside that range would play, but Home Assistant would
    read the star as not playing anything (the shows use 1..22, 101 and 102).
    """
    outside = {name: show_effect(name) for name in SHOW_NAMES}
    outside = {name: n for name, n in outside.items() if n not in IOTBT_ANIMATION_MODELS}
    assert outside == {}


def test_show_command_color_swap_red_green_and_white() -> None:
    """Swapping red and green mirrors saturated hues and leaves white untouched."""
    plain = show_command("Christmas 2")
    swapped = show_command("Christmas 2", swap="rg")
    assert swapped[:16] == plain[:16]
    # Christmas 2 records: red, white, green, white.
    assert plain[16:].hex() == "0064640000" + "0000640000" + "3c64640000" + "0000640000"
    assert swapped[16:].hex() == "3c64640000" + "0000640000" + "0064640000" + "0000640000"
    assert show_command("Christmas 2", swap="none") == plain
    assert show_command("Christmas 2", swap="nonsense") == plain


def test_show_command_swap_is_involution_for_all_shows() -> None:
    """Applying any swap twice restores every show's original packed HSV bytes."""
    for name in SHOW_NAMES:
        plain = bytes.fromhex(SHOWS[name])
        for swap in ("rg", "gb", "rb"):
            once = bytearray(show_command(name, swap=swap))
            assert len(once) == len(plain)
            assert once[:10] == plain[:10]
            assert once[15] == plain[15]
            _swap_record_hue(once, 10, swap)
            for index in range(once[15]):
                _swap_record_hue(once, 16 + 5 * index, swap)
            assert bytes(once) == plain


def test_swap_record_hue_handles_nonzero_background() -> None:
    """A saturated background record mirrors its hue the same way as foreground colors."""
    payload = bytearray(show_command("Christmas 2"))
    payload[10:15] = bytes.fromhex("0064640000")
    _swap_record_hue(payload, 10, "rg")
    assert payload[10:12].hex() == "3c64"
    assert payload[12:15].hex() == "640000"
