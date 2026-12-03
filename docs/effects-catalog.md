# Effects catalog

Every effect a symphony segment lamp (product 170 and its family) shows in Home Assistant's
**Effect** list, and where it comes from. Curtain lights have their own list (see the README).

| Family | Count | Source |
|---|---|---|
| Presets | see `core/presets.py` | Segment colour patterns built by this integration |
| Animations | 28 | The app's custom scene editor models (`core/animations.py`) |
| App scenes | 101 | Captured from the Surplife app 1.6.5 (`core/moods.py`) |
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
| Scribble | `set_pixels` (`E1 04`), and `save_effect` keeps the drawing |
| Playlist | `play_playlist` (`E1 02`): the lamp cycles through the steps itself |
| Rhythm | Not supported (uses the phone's microphone) |
| Timer | Use Home Assistant automations (the lamp's own timers are decoded below) |
| Settings → IC type, lights, calibration, default scene | Not exposed (device setup) |

The app's White page sends `E0 01 00 B1 00 00 00 00 <brightness> 00 00 14 00 00`. The
integration sends `E0 01 00 C1` white (RGB white). Both light the lamp white; switching to
the app's form is left for a hardware test.

## Commands decoded from the app

The 8-byte transport header has been removed from every payload below. Captured on
2026-12-02 from the app's Bluetooth log while a product 170 lamp was connected.

### `E1 04`: pixel frame (Scribble)

```
E1 04 <preview> <mode> <direction> <density> <speed> 00 <count>
      <count x (00 <hue/2> <saturation> <value> 64)>
```

- `preview` is 01 while the app's editor is open and 00 when it plays a saved drawing.
  Home Assistant sends 00.
- Modes: 0 static, 1 flowing, 2-4 twinkling stars (strobe, twinkle, breathe),
  5-7 stars wink (strobe, twinkle, breathe), 8 accumulate.
- Direction 1 is right and 2 is left. The app shows the picker only for flowing and accumulate.
- Density and speed are percentages.
- The hue is stored halved: green is `3C` and blue is `78`. A black point is `00 00 00 00 64`
  and is off.
- `count` is the lamp's LED point count. The app showed 29 on the test lamp. Home Assistant
  uses the strip profile when the lamp reports one, and 29 otherwise.
- Saving a drawing in the app sends the frame, then `EA 81`, then `E0 0E 01`. The drawing
  itself stays in the app.

### `E1 0D`: paint some points (the app's live brush)

```
E1 0D <mode> <direction> <density> <speed> 00 <hue/2> <saturation> <value> 64 <mask, 4 bytes>
```

The mask is MSB-first: point 1 is `80 00 00 00`. The fill tool sets every point
(`FF FF FF F8` for 29 points), and the eraser paints value 0. Home Assistant always sends a
whole `E1 04` frame instead.

### `E1 02`: playlist

```
E1 02 00 <count> <count x (<length> <E1 01 command> <seconds, 16-bit big endian>)>
```

Each step is a complete `E1 01` scene or animation command, the same bytes as the scene
itself. A step lasts 1-65535 seconds. The app's "Off" button sends a plain power off
(`71 24`). The app picks steps from scenes and custom scenes, not from Scribble drawings.
Home Assistant allows up to 16 steps; more have not been tried.

### Custom scenes

"Add Custom Scenes" sends `E1 01` previews with byte 2 = 01. Saving sends only `E0 0E 01`,
so the scene is kept by the app. Playing it sends an ordinary `E1 01` (byte 2 = 00), which
`set_animation` and `save_effect` already cover.

### `E0 05`: the lamp's own timers (not used)

```
E0 05 <slot> <flags> <hour> <minute> 00 00 <length> <E1 01 command> <checksum>
```

- The checksum is the sum of the bytes before it, modulo 256.
- A one-off timer had flags `F0`.
- Deleting slot 1 sends `E0 05 01 00 00 00 00 00 00 E6`.
- Opening the Timer page syncs the lamp clock
  (`10 14 <yy mm dd hh mm ss weekday> 00 0F <checksum>`) and reads the timer table
  (`11 1A 1B 0F 55`).
- Home Assistant automations do the same job, so the integration doesn't send these.

## App scenes

### Festival (29)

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
| Pitchfork music 2 | Sharp flash | 58 | 4 |
| St. Patrick's Day | Wave | 80 | 6 |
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
| Father's Day | Jump | 50 | 2 |
| New Year | Streamer | 80 | 3 |
| Children's Day | Horse racing | 80 | 8 |
| Easter | Chase | 80 | 5 |
| Birthday | Cycle | 40 | 3 |

### Life (31)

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
| Coffee time | Static gradient | 80 | 3 |
| Sunlight | Static fill | 80 | 2 |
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
| Explore | Building blocks | 80 | 1 |
| Childlike | Static fill | 80 | 3 |
| Camping | Horse racing | 80 | 8 |
| Bonfire Party | Meteor | 80 | 1 |
| Macaron | Static fill | 80 | 3 |
| Shadow | Collision | 80 | 2 |
| Show | Comet | 80 | 3 |

### Atmosphere (15)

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
| Alice in Wonderland | Chase | 80 | 7 |
| Disneyland | Cycle | 40 | 7 |
| Star Of Ocean | Gradient meteor | 50 | 7 |
| Lighting ceremony | Building blocks | 80 | 8 |
| Angel | Static gradient | 80 | 8 |

### Scenery (16)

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
| Midnight City | Faster light | 65 | 4 |
| Volcanic Eruption | Volcano | 80 | 1 |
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
