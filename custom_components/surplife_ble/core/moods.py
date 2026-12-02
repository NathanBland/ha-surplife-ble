"""The Surplife app's scenes ("moods") for symphony segment lamps.

Captured from app 1.6.5 on a product 170 lamp by tapping every scene and logging
the ``E1 01`` command it wrote (``tests/fixtures/app_scenes.json`` keeps the raw
payloads). Every scene is a built-in animation model with a fixed palette, so a
mood replays through the same command as ``set_animation``. Colours are kept as
the app's own hue/saturation/value records so the bytes match exactly (an RGB
round trip can be one step off).

The app sends every scene at brightness 100; Home Assistant sends the light's
requested brightness instead. Model 101 is Static Gradient and 102 Static Fill.
"""

from __future__ import annotations

import colorsys
from dataclasses import dataclass

from .animations import AnimationCommand

HSV = tuple[int, int, int]

CATEGORIES = ("Festival", "Life", "Atmosphere", "Scenery", "Mood")


@dataclass(frozen=True)
class Mood:
    """One app scene: an animation model and its palette."""

    name: str
    category: str
    model: int
    model_expand: int
    direction: int
    density: int
    speed: int
    colors: tuple[HSV, ...]  # (hue 0-359, saturation 0-100, value 0-100)

    def command(self, brightness: int = 100) -> AnimationCommand:
        """The animation command for this mood at ``brightness`` (1-100)."""
        return AnimationCommand(
            model=self.model,
            colors=tuple(hsv_to_rgb(color) for color in self.colors),
            brightness=max(1, min(100, brightness)),
            speed=self.speed,
            density=self.density,
            direction=self.direction,
            model_expand=self.model_expand,
            name=self.name,
            hsv=self.colors,
        )


def hsv_to_rgb(color: HSV) -> tuple[int, int, int]:
    """An app colour record as an RGB triple (for state and display only)."""
    hue, saturation, value = color
    red, green, blue = colorsys.hsv_to_rgb(hue / 360, saturation / 100, value / 100)
    return (round(red * 255), round(green * 255), round(blue * 255))


MOODS: tuple[Mood, ...] = (
    Mood("Christmas 1", "Festival", 3, 0, 1, 100, 80,
        (
            (0, 100, 100), (51, 100, 100), (119, 100, 100), (205, 100, 100), (266, 100, 100),
        ),
    ),
    Mood("Christmas 2", "Festival", 102, 0, 1, 100, 80,
        (
            (0, 100, 100), (0, 0, 100), (120, 100, 100), (0, 0, 100),
        ),
    ),
    Mood("Wine Festival", "Festival", 12, 0, 1, 100, 80,
        (
            (358, 100, 100), (358, 100, 100), (258, 100, 100), (358, 100, 100), (19, 100, 99),
            (358, 100, 100), (358, 100, 100),
        ),
    ),
    Mood("Lemon Festival", "Festival", 13, 0, 1, 100, 30, ((60, 100, 100), (30, 100, 100))),
    Mood("Oktoberfest", "Festival", 8, 0, 1, 100, 18, ((240, 100, 100), (0, 0, 100))),
    Mood("Midsummer Festival", "Festival", 1, 0, 1, 100, 80,
        (
            (0, 100, 100), (48, 100, 100), (270, 100, 89), (330, 100, 89),
        ),
    ),
    Mood("Halloween 1", "Festival", 21, 0, 1, 100, 80,
        (
            (179, 100, 100), (134, 100, 100), (23, 100, 100), (269, 100, 100), (243, 100, 100),
        ),
    ),
    Mood("Halloween 2", "Festival", 101, 0, 1, 100, 80,
        (
            (0, 100, 100), (24, 100, 100), (249, 100, 100), (139, 100, 100),
        ),
    ),
    Mood("Turkey party", "Festival", 2, 0, 6, 100, 80,
        (
            (21, 94, 100), (209, 80, 21), (21, 94, 100), (209, 80, 21), (209, 80, 21),
            (21, 94, 100), (21, 94, 100),
        ),
    ),
    Mood("Pitchfork music 1", "Festival", 11, 0, 1, 100, 90,
        (
            (330, 100, 100), (270, 100, 100), (21, 95, 100), (340, 81, 100), (21, 95, 100),
            (300, 100, 100),
        ),
    ),
    Mood("Pitchfork music 2", "Festival", 11, 0, 1, 15, 58,
        (
            (0, 100, 100), (0, 0, 100), (22, 95, 100), (90, 100, 100),
        ),
    ),
    Mood("St. Patrick's Day", "Festival", 1, 0, 1, 100, 80,
        (
            (120, 100, 100), (112, 50, 100), (0, 0, 100), (120, 100, 100), (112, 80, 100),
            (112, 60, 100),
        ),
    ),
    Mood("Pancake day", "Festival", 20, 0, 1, 100, 80,
        (
            (17, 100, 100), (16, 87, 100), (19, 100, 100), (21, 100, 100),
        ),
    ),
    Mood("Carnival", "Festival", 8, 0, 1, 100, 40,
        (
            (0, 100, 100), (39, 100, 100), (60, 100, 100), (120, 100, 100), (240, 100, 100),
            (210, 100, 100), (273, 100, 100),
        ),
    ),
    Mood("Pumpkin Festival", "Festival", 101, 0, 1, 100, 80,
        (
            (22, 95, 100), (0, 0, 0), (22, 95, 100), (0, 0, 0), (22, 95, 100), (0, 0, 0),
            (22, 95, 100), (0, 0, 0),
        ),
    ),
    Mood("Puppet Festival", "Festival", 15, 1, 1, 100, 80,
        (
            (0, 100, 100), (240, 100, 100), (0, 0, 100), (0, 100, 100), (60, 100, 100),
        ),
    ),
    Mood("Easter eggs", "Festival", 102, 0, 1, 100, 80,
        (
            (120, 100, 100), (270, 100, 100), (60, 100, 100), (23, 100, 100),
        ),
    ),
    Mood("Candy Cane (scene)", "Festival", 6, 0, 1, 100, 80,
        (
            (0, 100, 100), (60, 100, 100), (0, 100, 100), (60, 100, 100), (0, 100, 100),
            (60, 100, 100), (0, 100, 100), (60, 100, 100),
        ),
    ),
    Mood("Carnival Day", "Festival", 7, 0, 1, 100, 80,
        (
            (0, 100, 100), (0, 0, 100), (0, 0, 0), (240, 100, 100),
        ),
    ),
    Mood("The Spring Festival", "Festival", 3, 0, 1, 100, 80,
        (
            (0, 100, 100), (60, 100, 100), (0, 100, 100), (0, 100, 100), (60, 100, 100),
        ),
    ),
    Mood("Valentine's Day", "Festival", 8, 0, 1, 100, 40, ((340, 100, 100), (291, 100, 100))),
    Mood("Thanksgiving", "Festival", 6, 0, 1, 100, 80,
        (
            (59, 100, 100), (27, 100, 100), (195, 100, 100), (279, 100, 100),
        ),
    ),
    Mood("Mother's Day", "Festival", 2, 0, 1, 100, 80,
        (
            (320, 100, 100), (328, 21, 100), (273, 100, 100),
        ),
    ),
    Mood("Forest Day", "Festival", 9, 0, 1, 100, 80,
        (
            (165, 100, 100), (115, 100, 100), (80, 100, 100),
        ),
    ),
    Mood("Father's Day", "Festival", 10, 0, 1, 100, 50, ((208, 100, 100), (189, 100, 100))),
    Mood("New Year", "Festival", 3, 0, 1, 100, 80,
        (
            (0, 100, 100), (60, 100, 100), (314, 100, 100),
        ),
    ),
    Mood("Children's Day", "Festival", 7, 0, 1, 100, 80,
        (
            (14, 100, 100), (14, 100, 100), (65, 100, 100), (65, 100, 100), (134, 100, 100),
            (134, 100, 100), (203, 100, 100), (203, 100, 100),
        ),
    ),
    Mood("Easter", "Festival", 6, 0, 1, 100, 80,
        (
            (121, 100, 100), (40, 100, 100), (0, 100, 100), (284, 100, 100), (217, 100, 100),
        ),
    ),
    Mood("Birthday", "Festival", 8, 0, 1, 100, 40, ((0, 100, 100), (31, 100, 100), (60, 100, 100))),
    Mood("Tipsy", "Life", 13, 0, 1, 100, 1, ((22, 95, 100),)),
    Mood("Secret corner", "Life", 101, 0, 1, 100, 80, ((16, 85, 10),)),
    Mood("Fireworks on Earth", "Life", 16, 0, 1, 100, 80, ((60, 100, 100), (22, 95, 100))),
    Mood("Visual feast", "Life", 19, 0, 1, 100, 80, ((22, 95, 100),)),
    Mood("Wall lamp", "Life", 102, 0, 1, 100, 80, ((0, 0, 100),)),
    Mood("Market", "Life", 21, 0, 1, 100, 80, ((22, 95, 100), (0, 0, 100))),
    Mood("Graffiti Wall", "Life", 1, 0, 1, 100, 80,
        (
            (22, 95, 100), (0, 0, 0), (22, 95, 100), (0, 0, 0),
        ),
    ),
    Mood("Go Home", "Life", 101, 0, 1, 100, 80, ((21, 94, 65), (18, 92, 50), (22, 77, 56))),
    Mood("Inverted Image", "Life", 3, 0, 1, 100, 80,
        (
            (0, 0, 5), (0, 0, 7), (0, 0, 5), (210, 90, 12), (210, 90, 12), (0, 0, 5), (0, 0, 8),
            (0, 0, 5),
        ),
    ),
    Mood("City noise", "Life", 22, 0, 1, 100, 80,
        (
            (28, 96, 92), (240, 9, 56), (240, 9, 56), (240, 9, 56), (240, 9, 56), (28, 96, 92),
            (28, 96, 92), (240, 9, 56),
        ),
    ),
    Mood("Coffee time", "Life", 101, 0, 1, 100, 80, ((20, 100, 74), (0, 0, 36), (0, 0, 36))),
    Mood("Sunlight", "Life", 102, 0, 1, 100, 80, ((0, 0, 100), (0, 0, 0))),
    Mood("Patio", "Life", 2, 2, 1, 100, 80, ((22, 95, 100),)),
    Mood("Cozy", "Life", 102, 0, 1, 100, 80, ((22, 95, 100), (0, 0, 0))),
    Mood("Night View", "Life", 2, 2, 1, 100, 80, ((0, 0, 100),)),
    Mood("Moonlight", "Life", 102, 0, 1, 100, 80, ((0, 0, 100), (0, 0, 0), (0, 0, 0))),
    Mood("Little Beauty", "Life", 2, 1, 1, 100, 80, ((0, 0, 100), (0, 0, 100), (22, 95, 100))),
    Mood("Dining", "Life", 102, 0, 1, 100, 80, ((22, 95, 100), (0, 0, 0), (0, 0, 0))),
    Mood("Cloakroom", "Life", 3, 0, 1, 100, 80, ((0, 0, 100), (22, 95, 100), (22, 95, 100))),
    Mood("Rest", "Life", 102, 0, 1, 100, 80,
        (
            (22, 95, 100), (22, 95, 100), (0, 0, 0), (0, 0, 0), (0, 0, 0), (0, 0, 0), (22, 95, 100),
            (22, 95, 100),
        ),
    ),
    Mood("Stars", "Life", 4, 0, 1, 100, 100, ((0, 0, 100),)),
    Mood("Read", "Life", 102, 0, 1, 100, 80,
        (
            (0, 0, 100), (0, 0, 100), (0, 0, 0), (0, 0, 0), (0, 0, 0), (0, 0, 100), (0, 0, 100),
            (0, 0, 100),
        ),
    ),
    Mood("City Night View", "Life", 6, 0, 1, 100, 60,
        (
            (0, 0, 100), (22, 95, 100), (0, 0, 100), (22, 95, 100),
        ),
    ),
    Mood("Outdoor Lighting", "Life", 102, 0, 1, 100, 80,
        (
            (0, 0, 100), (0, 0, 0), (0, 0, 0), (240, 100, 100), (240, 100, 100), (0, 0, 0),
            (0, 0, 0), (0, 0, 100),
        ),
    ),
    Mood("Explore", "Life", 4, 0, 1, 100, 80, ((22, 95, 100),)),
    Mood("Childlike", "Life", 102, 0, 1, 100, 80, ((0, 0, 100), (60, 100, 100), (22, 95, 100))),
    Mood("Camping", "Life", 7, 2, 1, 100, 80,
        (
            (0, 0, 100), (0, 0, 100), (0, 0, 100), (0, 0, 100), (0, 0, 100), (0, 0, 100),
            (0, 0, 100), (0, 0, 100),
        ),
    ),
    Mood("Bonfire Party", "Life", 2, 0, 6, 100, 80, ((22, 95, 100),)),
    Mood("Macaron", "Life", 102, 0, 1, 100, 80, ((21, 100, 100), (46, 100, 100), (311, 60, 100))),
    Mood("Shadow", "Life", 15, 0, 1, 100, 80, ((22, 95, 100), (0, 0, 100))),
    Mood("Show", "Life", 17, 0, 1, 100, 80, ((0, 0, 100), (240, 100, 100), (0, 0, 100))),
    Mood("Coffee around", "Atmosphere", 102, 0, 1, 100, 80,
        (
            (22, 95, 100), (22, 82, 100), (36, 82, 100),
        ),
    ),
    Mood("Game", "Atmosphere", 1, 0, 1, 100, 80,
        (
            (120, 100, 100), (209, 100, 100), (300, 100, 100),
        ),
    ),
    Mood("Party", "Atmosphere", 3, 0, 1, 100, 80,
        (
            (24, 100, 100), (60, 100, 100), (180, 100, 100), (217, 100, 100), (300, 100, 100),
        ),
    ),
    Mood("Trend", "Atmosphere", 20, 0, 1, 100, 65,
        (
            (160, 100, 100), (186, 100, 100), (270, 100, 100),
        ),
    ),
    Mood("Sports", "Atmosphere", 5, 0, 1, 100, 80,
        (
            (266, 100, 100), (301, 100, 80), (215, 88, 100), (179, 100, 100),
        ),
    ),
    Mood("Holiday", "Atmosphere", 2, 2, 1, 100, 80,
        (
            (0, 100, 100), (30, 100, 100), (60, 100, 100), (120, 100, 100), (180, 100, 100),
            (240, 100, 100), (273, 100, 100),
        ),
    ),
    Mood("Dating", "Atmosphere", 9, 0, 1, 100, 80,
        (
            (57, 100, 100), (308, 99, 100), (340, 100, 100), (201, 100, 100),
        ),
    ),
    Mood("Meditation", "Atmosphere", 2, 0, 1, 100, 80, ((141, 99, 100), (203, 100, 100))),
    Mood("Work", "Atmosphere", 3, 0, 1, 100, 80, ((180, 55, 100), (0, 0, 100))),
    Mood("Dinner", "Atmosphere", 6, 0, 1, 100, 80,
        (
            (56, 100, 100), (38, 100, 100), (336, 100, 100),
        ),
    ),
    Mood("Alice in Wonderland", "Atmosphere", 6, 0, 1, 100, 80,
        (
            (0, 100, 100), (39, 100, 100), (60, 100, 100), (120, 100, 100), (240, 100, 100),
            (210, 100, 100), (273, 100, 100),
        ),
    ),
    Mood("Disneyland", "Atmosphere", 8, 0, 1, 100, 40,
        (
            (0, 100, 100), (39, 100, 100), (60, 100, 100), (120, 100, 100), (240, 100, 100),
            (210, 100, 100), (273, 100, 100),
        ),
    ),
    Mood("Star Of Ocean", "Atmosphere", 18, 0, 4, 100, 50,
        (
            (240, 100, 100), (240, 90, 100), (240, 80, 100), (240, 70, 100), (30, 100, 100),
            (30, 90, 100), (30, 80, 100),
        ),
    ),
    Mood("Lighting ceremony", "Atmosphere", 4, 0, 1, 100, 80,
        (
            (0, 0, 100), (30, 50, 100), (29, 60, 100), (30, 70, 100), (30, 80, 100), (30, 90, 100),
            (30, 100, 100), (24, 100, 100),
        ),
    ),
    Mood("Angel", "Atmosphere", 101, 0, 1, 100, 80,
        (
            (0, 0, 100), (0, 0, 65), (0, 0, 10), (0, 0, 12), (0, 0, 0), (0, 0, 0), (0, 0, 0),
            (0, 0, 21),
        ),
    ),
    Mood("Sunshine", "Scenery", 101, 0, 1, 100, 80, ((22, 96, 100), (68, 95, 79))),
    Mood("Starlit sky", "Scenery", 12, 0, 1, 100, 80,
        (
            (0, 0, 100), (0, 0, 0), (0, 0, 100), (0, 0, 0), (0, 0, 0),
        ),
    ),
    Mood("Iceland Blue", "Scenery", 3, 0, 1, 100, 80,
        (
            (181, 100, 100), (206, 100, 100), (199, 44, 100),
        ),
    ),
    Mood("Glacier Express", "Scenery", 6, 0, 1, 100, 80, ((185, 100, 100), (153, 100, 100))),
    Mood("Firefly Night", "Scenery", 12, 1, 1, 100, 60, ((207, 100, 100), (261, 100, 100))),
    Mood("Green Grass", "Scenery", 9, 0, 1, 100, 80, ((121, 100, 100), (90, 100, 100))),
    Mood("Northern Lights", "Scenery", 2, 0, 1, 100, 80,
        (
            (225, 100, 100), (191, 100, 100), (143, 100, 100),
        ),
    ),
    Mood("Dream Meteor", "Scenery", 18, 1, 1, 100, 80,
        (
            (68, 100, 100), (19, 100, 100), (187, 100, 100), (280, 100, 100), (0, 0, 100),
        ),
    ),
    Mood("Early Spring", "Scenery", 22, 0, 1, 100, 80,
        (
            (200, 100, 100), (158, 100, 100), (121, 100, 100),
        ),
    ),
    Mood("Late Autumn", "Scenery", 22, 0, 1, 100, 80,
        (
            (33, 98, 100), (60, 100, 100), (2, 100, 100),
        ),
    ),
    Mood("Midnight City", "Scenery", 20, 0, 2, 100, 65,
        (
            (49, 100, 100), (7, 99, 100), (324, 100, 100), (269, 100, 100),
        ),
    ),
    Mood("Volcanic Eruption", "Scenery", 19, 0, 2, 100, 80, ((0, 100, 100),)),
    Mood("Starry Night Sky", "Scenery", 13, 2, 1, 100, 60, ((60, 100, 100), (0, 0, 100))),
    Mood("Lightning and Thunder", "Scenery", 11, 0, 1, 100, 80, ((0, 0, 100), (200, 100, 100))),
    Mood("Meteor Shower", "Scenery", 17, 1, 1, 100, 80, ((52, 100, 100), (0, 0, 100))),
    Mood("Dream Fireworks", "Scenery", 16, 0, 1, 100, 80,
        (
            (0, 100, 100), (60, 100, 100), (120, 100, 100), (180, 100, 100), (296, 100, 100),
            (0, 0, 100),
        ),
    ),
    Mood("Summer Madrigal", "Mood", 9, 0, 1, 100, 80,
        (
            (136, 100, 100), (175, 100, 80), (61, 96, 100),
        ),
    ),
    Mood("Sea Dream", "Mood", 1, 0, 1, 100, 80,
        (
            (289, 95, 100), (319, 92, 100), (216, 100, 100), (198, 100, 100),
        ),
    ),
    Mood("Love and Dreams", "Mood", 15, 0, 1, 100, 80,
        (
            (325, 100, 100), (0, 100, 100), (279, 100, 100),
        ),
    ),
    Mood("Spring Fishing", "Mood", 10, 0, 1, 100, 50,
        (
            (94, 100, 100), (53, 100, 100), (27, 100, 100),
        ),
    ),
    Mood("Neon World", "Mood", 15, 0, 1, 100, 80,
        (
            (28, 100, 100), (68, 100, 100), (160, 100, 100), (235, 100, 100), (290, 100, 100),
        ),
    ),
    Mood("Dreamland", "Mood", 10, 0, 1, 100, 50,
        (
            (56, 100, 100), (27, 100, 100), (333, 100, 100), (294, 100, 100), (276, 100, 100),
        ),
    ),
    Mood("Summer Wind", "Mood", 6, 0, 1, 100, 80,
        (
            (70, 100, 100), (70, 100, 100), (127, 100, 100), (127, 100, 100), (127, 100, 100),
            (183, 100, 100), (183, 100, 100), (183, 100, 100),
        ),
    ),
    Mood("Planet Journey", "Mood", 18, 0, 1, 100, 80,
        (
            (271, 100, 100), (309, 100, 100), (187, 100, 100), (220, 100, 100),
        ),
    ),
    Mood("Warning (scene)", "Mood", 14, 0, 1, 100, 50, ((0, 100, 100), (231, 100, 100))),
    Mood("Color Collision", "Mood", 4, 1, 1, 100, 80, ((0, 100, 100), (231, 100, 100))),
)

MOODS_BY_NAME: dict[str, Mood] = {mood.name: mood for mood in MOODS}
MOOD_NAMES: list[str] = [mood.name for mood in MOODS]


def mood_named(name: str) -> Mood:
    """The mood called ``name``."""
    try:
        return MOODS_BY_NAME[name]
    except KeyError:
        raise ValueError(f"unknown mood {name!r}") from None
