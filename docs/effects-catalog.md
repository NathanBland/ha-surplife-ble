# Effects catalog

Every effect a symphony segment lamp (product 170 and its family) shows in Home Assistant's
**Effect** list, and where it comes from. Curtain lights have their own list (see the README).

| Family | Count | Source |
|---|---|---|
| Presets | see `core/presets.py` | Segment colour patterns built by this integration |
| Animations | 28 | The app's custom scene editor models (`core/animations.py`) |
| App scenes | 89 | Captured from the Surplife app 1.6.5 (`core/moods.py`) |
| Saved effects | yours | `surplife_ble.save_effect` |

## How the app scenes were captured

Each scene was tapped in the Surplife app (1.6.5, Android) while it was connected to a
product 170 lamp, and the `E1 01` command it wrote was read from the app's Bluetooth log
(`HBConnectionImpl writer.bytes`). The raw payloads are in `tests/fixtures/app_scenes.json`,
and a test rebuilds every one byte for byte. The app sends scenes at brightness 100; Home
Assistant uses the brightness you ask for.

Two scene names clash with built-in effects, so they carry a suffix: **Warning (scene)** and
**Candy Cane (scene)**. The app lists every scene under each scene type (Christmas Lights,
Wreath, Fence and so on); the list is the same for all of them.

## What else the app offers, and how it maps

| App page | In Home Assistant |
|---|---|
| Colorful | Colour picker (`E1 03`, all segments) and `set_segments` |
| Scenes | The app scenes below |
| Scenes → Add Custom Scenes | `set_animation` with your colours, then `save_effect` |
| White | `white` (the app sends a different white command, `E0 01 00 B1`; see below) |
| Scribble | `set_segments` (Scribble drawings are per-segment colours) |
| Playlist | A Home Assistant script that steps through effects |
| Rhythm | Not supported (uses the phone's microphone) |
| Timer | Use Home Assistant automations |

The app's White page sends `E0 01 00 B1 00 00 00 00 <brightness> 00 00 14 00 00`. The
integration sends `E0 01 00 C1` white (RGB white). Both light the lamp white; switching to
the app's form is left for a hardware test.

## App scenes

### Festival (25)

| Scene | Animation | Speed | Colours |
|---|---|---|---|
| Christmas 1 | Streamer | 80 | 5 |
| Christmas 2 | Static fill | 80 | 4 |
| Wine Festival | Twinkling stars | 80 | 7 |
| Lemon Festival | Stars wink | 30 | 2 |
| Oktoberfest | Cycle | 18 | 2 |
| Midsummer Festival | Wave | 80 | 4 |
| Halloween 1 | Rainbow bridge | 80 | 5 |
| Halloween 2 | Static gradient | 80 | 4 |
| Turkey party | Meteor | 80 | 7 |
| Pitchfork music 1 | Sharp flash | 90 | 6 |
| Pancake day | Faster light | 80 | 4 |
| Carnival | Cycle | 40 | 7 |
| Pumpkin Festival | Static gradient | 80 | 8 |
| Puppet Festival | Collision | 80 | 5 |
| Easter eggs | Static fill | 80 | 4 |
| Candy Cane (scene) | Chase | 80 | 8 |
| Carnival Day | Horse racing | 80 | 4 |
| The Spring Festival | Streamer | 80 | 5 |
| Valentine's Day | Cycle | 40 | 2 |
| Thanksgiving | Chase | 80 | 4 |
| Mother's Day | Meteor | 80 | 3 |
| Forest Day | Breathe | 80 | 3 |
| Children's Day | Horse racing | 80 | 8 |
| Easter | Chase | 80 | 5 |
| Birthday | Cycle | 40 | 3 |

### Life (27)

| Scene | Animation | Speed | Colours |
|---|---|---|---|
| Tipsy | Stars wink | 1 | 1 |
| Secret corner | Static gradient | 80 | 1 |
| Fireworks on Earth | Fireworks | 80 | 2 |
| Visual feast | Volcano | 80 | 1 |
| Wall lamp | Static fill | 80 | 1 |
| Market | Rainbow bridge | 80 | 2 |
| Graffiti Wall | Wave | 80 | 4 |
| Go Home | Static gradient | 80 | 3 |
| Inverted Image | Streamer | 80 | 8 |
| City noise | Gradient overlay | 80 | 8 |
| Patio | Meteor | 80 | 1 |
| Cozy | Static fill | 80 | 2 |
| Night View | Meteor | 80 | 1 |
| Moonlight | Static fill | 80 | 3 |
| Little Beauty | Meteor | 80 | 3 |
| Dining | Static fill | 80 | 3 |
| Cloakroom | Streamer | 80 | 3 |
| Rest | Static fill | 80 | 8 |
| Stars | Building blocks | 100 | 1 |
| Read | Static fill | 80 | 8 |
| City Night View | Chase | 60 | 4 |
| Outdoor Lighting | Static fill | 80 | 8 |
| Camping | Horse racing | 80 | 8 |
| Bonfire Party | Meteor | 80 | 1 |
| Macaron | Static fill | 80 | 3 |
| Shadow | Collision | 80 | 2 |
| Show | Comet | 80 | 3 |

### Atmosphere (13)

| Scene | Animation | Speed | Colours |
|---|---|---|---|
| Coffee around | Static fill | 80 | 3 |
| Game | Wave | 80 | 3 |
| Party | Streamer | 80 | 5 |
| Trend | Faster light | 65 | 3 |
| Sports | Running water | 80 | 4 |
| Holiday | Meteor | 80 | 7 |
| Dating | Breathe | 80 | 4 |
| Meditation | Meteor | 80 | 2 |
| Work | Streamer | 80 | 2 |
| Dinner | Chase | 80 | 3 |
| Star Of Ocean | Gradient meteor | 50 | 7 |
| Lighting ceremony | Building blocks | 80 | 8 |
| Angel | Static gradient | 80 | 8 |

### Scenery (14)

| Scene | Animation | Speed | Colours |
|---|---|---|---|
| Sunshine | Static gradient | 80 | 2 |
| Starlit sky | Twinkling stars | 80 | 5 |
| Iceland Blue | Streamer | 80 | 3 |
| Glacier Express | Chase | 80 | 2 |
| Firefly Night | Twinkling stars | 60 | 2 |
| Green Grass | Breathe | 80 | 2 |
| Northern Lights | Meteor | 80 | 3 |
| Dream Meteor | Gradient meteor | 80 | 5 |
| Early Spring | Gradient overlay | 80 | 3 |
| Late Autumn | Gradient overlay | 80 | 3 |
| Starry Night Sky | Stars wink | 60 | 2 |
| Lightning and Thunder | Sharp flash | 80 | 2 |
| Meteor Shower | Comet | 80 | 2 |
| Dream Fireworks | Fireworks | 80 | 6 |

### Mood (10)

| Scene | Animation | Speed | Colours |
|---|---|---|---|
| Summer Madrigal | Breathe | 80 | 3 |
| Sea Dream | Wave | 80 | 4 |
| Love and Dreams | Collision | 80 | 3 |
| Spring Fishing | Jump | 50 | 3 |
| Neon World | Collision | 80 | 5 |
| Dreamland | Jump | 50 | 5 |
| Summer Wind | Chase | 80 | 8 |
| Planet Journey | Gradient meteor | 80 | 4 |
| Warning (scene) | Warning | 50 | 2 |
| Color Collision | Building blocks | 80 | 2 |
