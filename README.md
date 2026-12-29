<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/NathanBland/ha-surplife-ble/main/custom_components/surplife_ble/brand/dark_logo@2x.png">
    <img src="https://raw.githubusercontent.com/NathanBland/ha-surplife-ble/main/custom_components/surplife_ble/brand/logo@2x.png" alt="Surplife BLE" width="420">
  </picture>
</p>

<p align="center">
  Local Bluetooth control of Surplife and MagicHome2 LED lamps and curtain lights in Home Assistant.<br>
  No cloud, no account, no phone needed.
</p>

<p align="center">
  <a href="https://github.com/NathanBland/ha-surplife-ble/releases"><img src="https://img.shields.io/github/v/release/NathanBland/ha-surplife-ble?include_prereleases&style=for-the-badge" alt="Release"></a>
  <a href="https://github.com/hacs/integration"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5.svg?style=for-the-badge" alt="HACS Custom"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge" alt="License: MIT"></a>
</p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=NathanBland&repository=ha-surplife-ble&category=integration"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open in HACS"></a>
  <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=surplife_ble"><img src="https://my.home-assistant.io/badges/config_flow_start.svg" alt="Add the integration"></a>
</p>

## Highlights

- 🔌 **Local and private.** Talks to the light over Bluetooth, directly or through an
  ESPHome Bluetooth proxy. Nothing leaves your network.
- 🔍 **Found automatically.** Lights that advertise as `IOTBT…` show up under
  **Discovered** in Home Assistant.
- 🌈 **Color and brightness**, with state read back from the lamp.
- 🎨 **Segment lamps:** a color per segment, eight presets (Rainbow, Sunset, Ocean…),
  28 built-in animations with your own colors and speed, and all 101 of the app's scenes
  (Christmas, Halloween, Starry Night Sky…).
- 💾 **Saved effects:** name your favorite look and pick it from the Effect list, a scene or
  an automation.
- 🖼️ **Curtain lights:** show pictures and GIFs on the 20×20 grid and keep a
  library of animations in Home Assistant.
- **Matrix panels:** show firmware-safe images and GIFs, change brightness, GIF speed and
  clock style over one persistent Bluetooth session.
- 📶 **Plays nicely with the Surplife app.** Home Assistant lets go of the light when idle, so
  the app can still connect. Matrix panels are the exception and keep their session open.

## Contents

- [Supported lights](#supported-lights)
- [Installation](#installation)
- [Setup](#setup)
- [Using your light](#using-your-light)
  - [Segment lamps: presets, segments and animations](#segment-lamps)
  - [Saved effects](#saved-effects)
  - [Curtain lights](#curtain-lights)
  - [Matrix panels](#matrix-panels)
- [Examples](#examples)
- [Automation triggers and conditions](#automation-triggers-and-conditions)
- [Actions reference](#actions-reference)
- [Options](#options)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Removing the integration](#removing-the-integration)
- [Contributing and development](#contributing-and-development)

## Supported lights

| Light | Product ID | What works | Status |
| --- | --- | --- | --- |
| MIHEAL DX23012 floor lamp and other symphony segment lamps | 170 | Power, color, brightness, segments, presets, animations, saved effects (white needs a retest) | ✅ Tested on two lamps |
| Idena 30521 / `DUL100LRGBRCT` 100 LED RGB string (Surplife app) | 170 | Power, color, white, brightness, segments, presets, animations, app scenes | ✅ Confirmed on hardware |
| Folhuinsop 48 LED Bethlehem star tree topper (`IOTBT17E`) | 2 (advertised as 514) | Power, color, white, brightness, the app's 101 shows | ✅ Confirmed on hardware, no segments ([#18](https://github.com/NathanBland/ha-surplife-ble/issues/18)) |
| IOTBT curtain lights (for example `IOTBT437`, `IOTBT784`) | 0xC2 (194) | Power, color, brightness, effects, pictures and GIFs, saved effects | ✅ Confirmed on hardware |
| Surplife LED matrix panel (`IOTBT905`) | 0x00DD (221) | Power, brightness, images/GIFs, speed, clock style | Confirmed on hardware; reports a 96x16 grid |
| Curtain lights with the same app protocol (20x20 grid) | 113, 123, 172, 173, 230, 247, 555, 569, 600, 610, 611, 612, 617, 625, 626, 627, 629, 640, 641, 651, 653, 654, 655, 665, 668, 669, 670, 671 | As above | ⚠️ Experimental, untested |
| Curtain lights with other grid sizes (13x10 to 48x16) | 97, 111, 112, 117, 136, 137, 138, 199, 234, 235, 236, 516, 525, 570, 603, 606 | As above | ⚠️ Experimental; grids other than 20x20 are untested |

The same controller ships on many strings and lamps. They usually report product 170 with a
different LED version, and work like the DX23012 without a code change.

Other lights named `IOTBT…` may use different commands. The name alone doesn't prove a light
will work. Not sure what you have? Add it anyway, then
[download the diagnostics](#reporting-a-problem): the product ID is in there.
Reports about other models are very welcome in the
[issues](https://github.com/NathanBland/ha-surplife-ble/issues).

## Installation

**You need:** Home Assistant 2025.10 or later, and Bluetooth that Home Assistant can use: a
built-in or USB adapter, or an
[ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html) near the light.

### HACS (recommended)

1. Click **Open in HACS** above. Or, in HACS, open the ⋮ menu, choose **Custom repositories**
   and add `https://github.com/NathanBland/ha-surplife-ble` as an **Integration**.
2. Download **Surplife BLE**. To try a pre-release, turn on **Show beta versions** in the
   download dialog.
3. Restart Home Assistant.

### Manual

1. Download the latest [release](https://github.com/NathanBland/ha-surplife-ble/releases).
2. Copy `custom_components/surplife_ble/` into the `custom_components/` folder of your Home
   Assistant configuration.
3. Restart Home Assistant.

## Setup

1. Switch the light on and close the Surplife app on your phone (the light accepts one
   Bluetooth connection at a time).
2. Home Assistant shows the light under **Settings → Devices & services → Discovered**. Click
   **Add**. Or click **Add the integration** above and pick the light from the list.
3. If it isn't listed, enter its Bluetooth address by hand. A BLE scanner app (such as nRF
   Connect) shows it; the light advertises as `IOTBT` plus a short code, for example
   `IOTBT144`.

| Field | What to enter |
| --- | --- |
| Device / Bluetooth address | Pick the light from the list, or type its address: a MAC such as `08:65:F0:A1:39:10` (any case) or, on macOS, the UUID Bluetooth shows for it. |
| Name | Optional. The device name in Home Assistant. Left empty, it is "Surplife BLE light". |

To rename the light later, or to move its entities to a replacement lamp with a new address,
use **⋮ → Reconfigure** on the integration entry. The entities keep their IDs and history.

The discovery card names the product when the light's advertisement includes it, for example
`IOTBT144: MIHEAL DX23012 floor lamp (product 170)`. The device page then shows the firmware
version before Home Assistant has read the light's state.

The light appears as one device with a light entity and an **External change** event (see
[Automation triggers and conditions](#automation-triggers-and-conditions)). Segment lamps get
one extra light per segment after the first connection, and curtains get a Screen, a preview
image and a speed control.

## Using your light

The light works like any other Home Assistant light: on and off, color, white and
brightness from the dashboard, scenes and automations. The **Effect** list holds everything
else, and what it shows depends on the light.

### Segment lamps

**Presets.** Rainbow, Sunset, Ocean, Forest, Fire, Aurora, Candy cane and Red / blue paint
the lamp in bands of color. Choose **off** to go back to a single color.

**Segment lights.** Each segment has its own light entity, from "Segment 1" (top) to
"Segment 20" (bottom), with its own color picker. A segment's brightness scales its color,
because the lamp has one brightness. Changes made together, for example from a scene, go out
as one write. Turning every segment off turns the lamp off.

Segment lights start **disabled** on lights added from version 0.4.0 on, so twenty extra
entities don't fill the device page. Presets, animations, saved effects and scenes work
without them. To use them, open the light's device page, click **+N entities not shown**
(or go to **Settings → Devices & services → Entities**), select the segments and enable
them. Lights set up with an earlier version keep their segment lights as they were.

**Animations.** The Effect list has 28 built-in animations. They run in rainbow colors at
speed 50. Use the [`set_animation`](#actions-reference) action to choose your own colors, speed,
density and direction.

| Animation | Preview | What it does |
|---|---|---|
| Breathe | <img src="docs/images/animations/breathe.gif" width="240" alt="Breathe preview"> | The whole lamp fades in and out, one color at a time. |
| Alternate breath | <img src="docs/images/animations/alternate-breath.gif" width="240" alt="Alternate breath preview"> | Every other segment fades in while its neighbors fade out. ¹ |
| Async breathe | <img src="docs/images/animations/async-breathe.gif" width="240" alt="Async breathe preview"> | Each segment fades in and out a little after the one before. ¹ |
| Cycle | <img src="docs/images/animations/cycle.gif" width="240" alt="Cycle preview"> | Bands of color step along the lamp. |
| Sync gradient | <img src="docs/images/animations/sync-gradient.gif" width="240" alt="Sync gradient preview"> | The whole lamp blends smoothly from color to color. ¹ |
| Async gradient | <img src="docs/images/animations/async-gradient.gif" width="240" alt="Async gradient preview"> | A smooth rainbow that slides along the lamp. ¹ |
| Rainbow bridge | <img src="docs/images/animations/rainbow-bridge.gif" width="240" alt="Rainbow bridge preview"> | A rainbow builds up segment by segment, then clears. |
| Gradient overlay | <img src="docs/images/animations/gradient-overlay.gif" width="240" alt="Gradient overlay preview"> | Each new color sweeps over the last with a soft edge. |
| Wave | <img src="docs/images/animations/wave.gif" width="240" alt="Wave preview"> | Bands of color roll along the lamp, brightening and dimming. |
| Meteor | <img src="docs/images/animations/meteor.gif" width="240" alt="Meteor preview"> | A light shoots along the lamp with a fading tail. |
| Gradient meteor | <img src="docs/images/animations/gradient-meteor.gif" width="240" alt="Gradient meteor preview"> | A meteor whose tail runs through your colors. |
| Comet | <img src="docs/images/animations/comet.gif" width="240" alt="Comet preview"> | A bright head with a long tail. |
| Streamer | <img src="docs/images/animations/streamer.gif" width="240" alt="Streamer preview"> | Short dashes of color run along the lamp. |
| Running water | <img src="docs/images/animations/running-water.gif" width="240" alt="Running water preview"> | Your colors flow along the lamp like water. |
| Chase | <img src="docs/images/animations/chase.gif" width="240" alt="Chase preview"> | Every third segment lights and the dots chase each other. |
| Horse racing | <img src="docs/images/animations/horse-racing.gif" width="240" alt="Horse racing preview"> | Several lights race each other at different speeds. |
| Building blocks | <img src="docs/images/animations/building-blocks.gif" width="240" alt="Building blocks preview"> | Blocks slide along and stack at the far end. |
| Faster light | <img src="docs/images/animations/faster-light.gif" width="240" alt="Faster light preview"> | A light runs along the lamp, faster each time. |
| Volcano | <img src="docs/images/animations/volcano.gif" width="240" alt="Volcano preview"> | Color rises up the lamp and falls back. |
| Collision | <img src="docs/images/animations/collision.gif" width="240" alt="Collision preview"> | Two lights race in from the ends and burst where they meet. |
| Fireworks | <img src="docs/images/animations/fireworks.gif" width="240" alt="Fireworks preview"> | A light shoots up and bursts into colors. |
| Jump | <img src="docs/images/animations/jump.gif" width="240" alt="Jump preview"> | The whole lamp jumps from color to color. |
| Sharp flash | <img src="docs/images/animations/sharp-flash.gif" width="240" alt="Sharp flash preview"> | The whole lamp strobes through your colors. |
| Twinkling stars | <img src="docs/images/animations/twinkling-stars.gif" width="240" alt="Twinkling stars preview"> | Random segments twinkle softly in your colors. |
| Stars wink | <img src="docs/images/animations/stars-wink.gif" width="240" alt="Stars wink preview"> | Random segments blink quickly, like winking stars. |
| Warning | <img src="docs/images/animations/warning.gif" width="240" alt="Warning preview"> | The two halves of the lamp flash in turn. |
| Static gradient | <img src="docs/images/animations/static-gradient.gif" width="240" alt="Static gradient preview"> | A still gradient through your colors. |
| Static fill | <img src="docs/images/animations/static-fill.gif" width="240" alt="Static fill preview"> | Still blocks of each color. |

The previews are illustrations of a 20-segment lamp, not recordings, so the real effect on
your lamp may differ. ¹ These come from the app's newer effect list, and some lamps may not
accept them.

Choosing your own settings with `set_animation` is the same as the app's **Add Custom Scenes**;
save the result with
[`save_effect`](#saved-effects).

**App scenes.** The 101 scenes from the Surplife app's Festival, Life, Atmosphere, Scenery and
Mood tabs are in the Effect list under their app names, such as *Christmas 1*, *Halloween 2*,
*Bonfire Party* and *Starry Night Sky*. They play with the brightness you choose. Two have a
suffix because a built-in effect already uses the name: *Warning (scene)* and *Candy Cane
(scene)*. The full list is in [docs/effects-catalog.md](docs/effects-catalog.md).

**Pixel drawings.** [`set_pixels`](#actions-reference) works like the app's **Scribble** page.
It gives each LED point its own color (black points stay off), and the lamp can play the
drawing static, flowing, twinkling, winking or accumulating. Save a drawing with
[`save_effect`](#saved-effects).

**Modes set from the app or remote.** If the lamp reports a mode the integration doesn't
know yet (for example a music mode picked in the Surplife app), Home Assistant keeps
control. The lamp doesn't report a color picked on its remote, so Home Assistant shows the
light as on with no color until you set one from Home Assistant. While a playlist or an
unsaved drawing plays, the effect is empty rather than "off". If a light from an unknown product reports a
state it can't read, commands are refused with a message asking you to switch the light
to a color or scene first.

**Playlists.** [`play_playlist`](#actions-reference) works like the app's **Playlist** page. It
sends a list of scenes and animations, each with a duration, and the lamp cycles through them
by itself, so Home Assistant doesn't need to stay connected.

<details>
<summary>More about segments and animations</summary>

- The integration asks the lamp for its segment count once, and uses 20 if the lamp doesn't
  answer.
- The lamp doesn't report segment colors, so after a restart each segment shows the lamp's
  single color until a pattern is set again.
- Brightness changes keep the pattern or animation. A single color or white replaces it.
- While an animation runs, the segment lights show as off.
- Not every lamp may accept every animation. Alternate breath, Async breathe and the two
  gradient effects come from the app's newer effect list.

</details>

### Saved effects

Found a look you like? Save it under a name and it appears in the light's **Effect** list,
ready for the dashboard, a scene or an automation.

1. Set the light up from Home Assistant: an animation with your colors, a preset, segment
   colors, or (on a curtain) a picture.
2. Call **Surplife BLE: Save effect** with a name:

   ```yaml
   action: surplife_ble.save_effect
   target:
     entity_id: light.floor_lamp
   data:
     name: Movie night
   ```

3. Pick **Movie night** from the Effect list whenever you want it back.

On a curtain you can also save a picture or GIF straight from a file, URL or your media
library, without showing it first:

```yaml
action: surplife_ble.save_effect
target:
  entity_id: light.curtain
data:
  name: Campfire
  source: /config/www/animations/fire.gif   # a path, http(s) URL or media-source ID
  speed: 40
```

| Light | What can be saved |
| --- | --- |
| Segment lamps | The running animation (colors, speed, density, direction) or the segment colors |
| Curtains | A picture or GIF, with its speed, brightness and orientation |
| Other lights | Nothing yet |

<details>
<summary>Good to know</summary>

- Names are up to 40 characters and can't match a built-in effect or preset (case doesn't
  matter). `surplife_ble.delete_effect` removes a saved effect.
- Saving without a `source` stores what Home Assistant last sent. The lamp can't tell Home
  Assistant about effects set in the Surplife app, so start the effect from Home Assistant
  first.
- Saved effects live in Home Assistant (`.storage/surplife_ble.library.*`, pictures in
  `surplife_ble/library/`), so backups include them. Removing the device deletes them.
- **A curtain holds one uploaded animation at a time.** Picking a saved picture uploads it
  (about 30 seconds, and a write to the curtain's flash memory) unless Home Assistant knows it
  is already there; then it starts at once. If the Surplife app uploaded something since, use
  `play_effect` with `force_upload: true`. Avoid switching between saved pictures from a fast
  automation.

</details>

### Curtain lights

> [!NOTE]
> Product `0xC2` (`194`) is confirmed on hardware (`IOTBT437`, `IOTBT784`), though not by
> this project's maintainer (no curtain here). The other curtain product IDs and grid sizes
> other than 20×20 come from the Surplife app's device table and are untested. Please share
> what works, and what doesn't, in the
> [issues](https://github.com/NathanBland/ha-surplife-ble/issues).

A curtain gets four entities on one device:

| Entity | What it does |
| --- | --- |
| Light | Power, color, brightness and the effect list |
| Screen (media player) | Shows pictures and GIFs on the 20×20 grid; browse your media library |
| Screen preview (image) | What the last upload looks like |
| Animation speed (number) | Speed of the stored animation, 1 to 100 |

**Show a picture.** Open the Screen in the media browser and pick an image or GIF, or call
`media_player.play_media` with a media-source item, an `http(s)` URL (5 MB at most), or a file
in a folder listed in
[`allowlist_external_dirs`](https://www.home-assistant.io/integrations/homeassistant/#allowlist_external_dirs).
The picture is scaled to 20×20, written to the curtain and played. Play loops it, pause holds
the first frame, stop turns the curtain off.

**Effects.** `Animation (uploaded)` plays what is stored in the curtain. The other 17 entries
are the curtain's built-in effects. The curtain has exactly 17, matching the app's 17 preview
tiles; IDs 18 and above do nothing on the device, so they are not offered. The names are ours,
the app shows none. The descriptions follow the app's preview tiles and its code; the findings
doc has more detail.

| ID | Name | What the app shows for it |
| --- | --- | --- |
| 1 | Color flash | The whole curtain shows one color at a time, stepping through red, magenta, purple, blue, cyan, green, yellow and orange |
| 2 | Rainbow diagonal | Diagonal rainbow stripes that move |
| 3 | Rainbow stripes | Like ID 2, but with rainbow stripes in columns |
| 4 | Rainbow checker | Like ID 2, but as a checker of dots that changes in steps (the colors alternate with black) |
| 5 | Rainbow lines | Rainbow lines, one per row, that blink |
| 6 | Blue white stripes | Blue and white diagonal stripes sweeping diagonally |
| 7 | Purple cyan sweep | Wide purple and cyan diagonal stripes |
| 8 | Primary bands | Yellow, red and blue horizontal bands sweeping up |
| 9 | Rainbow fill | Rainbow bands fill the lower half, the upper half stays blank |
| 10 | Rainbow stack | A red line above rainbow lines that stack up one at a time, like Tetris |
| 11 | Rainbow stack sideways | The same stacking, from the side |
| 12 | Ice rain | White lines at the top with a dark fade below, like falling rain |
| 13 | Rainbow bands | Rainbow bands, one per row, that animate (the app's tile shows a gradient of cyan, green, yellow and orange from top to bottom) |
| 14 | RGB noise | Random colored pixels |
| 15 | Purple rain | A dark-to-purple vertical gradient, like falling rain |
| 16 | Red blue cross | A red and a blue swipe cross each other and turn purple where they overlap |
| 17 | Color cycle | The whole curtain fades smoothly through the same eight colors as ID 1 |

**Set it up once.** Click **Configure** on the curtain:

- **Controller side:** the side the controller box hangs on when you look at the curtain, so
  pictures come out the right way round. Turn on **Upside down** if it hangs upside down.
- **Color calibration:** LEDs aren't a screen; green tends to be strong and pastel colors
  look pale. Set a gain per color (0.0 to 2.0) and a gamma (0.2 to 4.0); 1.0 changes nothing.
  Tip: fully saturated colors work best (a good LED orange is `#FF3C00`, not `#FF7518`).

<details>
<summary>Curtain details: play modes, limits and flash wear</summary>

- The curtain never reports its color or brightness, so Home Assistant shows the last values
  it sent and marks the state as assumed. Power, effect and animation state are read back.
- The curtain is RGB only; it has no white channel.
- Every new upload writes the curtain's flash memory, so the animation survives power cuts and
  plays without Bluetooth. `upload_animation` and the Screen (`media_player.play_media`) skip
  rewriting flash when Home Assistant knows the exact same picture is already stored unless
  `force_upload: true` is set (for example after uploading from the Surplife app). Don't
  upload different pictures from a fast automation; use `play_animation` to restart what is
  stored.
- The flash holds 102,400 bytes: 128 frames at 20×20. Larger grids hold fewer frames (56
  at 30×30) and smaller ones more (up to 393 at 13×10), though only 20×20 has been
  tested on hardware. A 128-frame upload takes about 30 seconds. With a weak Bluetooth
  link the upload stops with an error such as `no reply to upload step 'content 98'` instead of
  losing frames; move the adapter or proxy closer.
- The preview is kept in memory and is empty after a restart until the next upload.
- The `controller_side` and `flip` fields of `upload_animation` override the device option
  for one call. The preview always shows the picture as you see it.

| Play mode | Behavior |
| --- | --- |
| 0 | Loop all frames |
| 1 | Loop all frames (default, what the Surplife app sends) |
| 2 and up | Hold frame 1 |

</details>

### Matrix panels

A supported matrix panel gets five entities on one device:

| Entity | What it does |
| --- | --- |
| Light | Power and brightness only |
| Matrix screen (media player) | Encodes and uploads images and GIFs |
| Animation speed (number) | GIF playback speed, 1 to 100 |
| Matrix animation (select) | Plays one of the eighteen bundled animations |
| Clock style (select) | One of the panel's eight firmware clock styles |

The config flow stores the panel geometry reported by its init handshake. For example,
`IOTBT905` (product `0x00DD`) reports **96x16**. Images are scaled dynamically to the reported
grid, so other sizes in the same protocol family use the same code path.

**Show a picture or GIF.** Use the media player's media browser, or call
`media_player.play_media` with a media-source item, an `http(s)` URL (5 MB at most), or a file
in an allowed directory. The conversion runs outside the event loop and enforces the
firmware-safe envelope: one global palette, at most 60 frames, at least 100 ms per frame,
and at most 52 KiB. Choose `fill`, `fit` or `stretch` in the Matrix options. Unsupported,
corrupt or impossible inputs fail with an error before anything is uploaded.

**Persistent connection and Bluetooth slots.** Matrix firmware can freeze after roughly
6-7 separate BLE connections per power cycle. The integration therefore keeps one
long-lived connection open instead of disconnecting when idle or polling periodically. On a
dropped link it waits with exponential backoff and performs a fresh init handshake on
reconnect. After five failed connection attempts it enters a 15-minute cooldown before
trying again; while no connectable BLE route is advertised it waits without opening
connections. While Home Assistant is running, a Matrix panel therefore permanently occupies
one of an ESPHome Bluetooth proxy's three active connection slots. Close the Surplife app
before adding the panel and leave enough proxy capacity for other Bluetooth devices.

**RAM-only uploads.** Uploaded content is lost when the panel loses power. Enable
**Re-apply last media on reconnect** to keep the encoded GIF in memory and send it again
after a reconnect. The panel's cache check still runs first, so unchanged content is
activated without retransmitting the file. The buffer is memory-only and does not survive a
Home Assistant restart.

**Bundled animations.** Every bundled Matrix animation is 60 frames at 100 ms per frame:
a seamless 6-second loop at 10 fps. The stored sources are 90x12 and the integration converts
them to the panel's reported grid. `Ambient cyberpunk` and `CYBE glitch` were resampled from
90 to 60 frames; the other sixteen loops are generated locally or bundled as 60-frame sources.

| Animation | Preview | What it does |
|---|---|---|
| Ambient cyberpunk | <img src="docs/images/matrix-animations/ambient-cyberpunk.gif" width="270" alt="Ambient cyberpunk preview"> | A neon cyberpunk cityscape glows and shifts. |
| CYBE glitch | <img src="docs/images/matrix-animations/cybe-glitch.gif" width="270" alt="CYBE glitch preview"> | A glitchy neon CYBE sequence flashes across the grid. |
| Wobble rainbow | <img src="docs/images/matrix-animations/wobble-rainbow.gif" width="270" alt="Wobble rainbow preview"> | Rainbow bands wobble and ripple across the panel. |
| Rainbow Flow | <img src="docs/images/matrix-animations/rainbow-flow.gif" width="270" alt="Rainbow Flow preview"> | A smooth rainbow streams diagonally across the panel. |
| Rainbow Wave | <img src="docs/images/matrix-animations/rainbow-wave.gif" width="270" alt="Rainbow Wave preview"> | Layered rainbow waves bend and breathe. |
| Rainbow Prism | <img src="docs/images/matrix-animations/rainbow-prism.gif" width="270" alt="Rainbow Prism preview"> | Concentric prismatic rings pulse outward from the center. |
| Rainbow Pulse | <img src="docs/images/matrix-animations/rainbow-pulse.gif" width="270" alt="Rainbow Pulse preview"> | Bright rainbow bands sweep past dark gaps. |
| Game of Life | <img src="docs/images/matrix-animations/game-of-life.gif" width="270" alt="Game of Life preview"> | A 60-generation toroidal cellular automaton with gliders. |
| Inferno | <img src="docs/images/matrix-animations/inferno.gif" width="270" alt="Inferno preview"> | Flickering flames and rising sparks. |
| Plasma Dream | <img src="docs/images/matrix-animations/plasma-dream.gif" width="270" alt="Plasma Dream preview"> | Layered rainbow plasma drifts and swirls. |
| Digital Rain | <img src="docs/images/matrix-animations/digital-rain.gif" width="270" alt="Digital Rain preview"> | Glowing green columns of falling digital rain. |
| Warp Starfield | <img src="docs/images/matrix-animations/warp-starfield.gif" width="270" alt="Warp Starfield preview"> | Stars streak outward through a warp tunnel. |
| Neon Tunnel | <img src="docs/images/matrix-animations/neon-tunnel.gif" width="270" alt="Neon Tunnel preview"> | Pulsing neon rings and spokes race through a tunnel. |
| Aurora | <img src="docs/images/matrix-animations/aurora.gif" width="270" alt="Aurora preview"> | Green and blue aurora curtains shimmer under stars. |
| Fireworks | <img src="docs/images/matrix-animations/fireworks.gif" width="270" alt="Fireworks preview"> | Rockets rise and burst into colorful fireworks. |
| Synthwave Grid | <img src="docs/images/matrix-animations/synthwave-grid.gif" width="270" alt="Synthwave Grid preview"> | A neon sunset, stars and a moving perspective grid. |
| Equalizer | <img src="docs/images/matrix-animations/equalizer.gif" width="270" alt="Equalizer preview"> | Colorful equalizer bars bounce in rhythm. |
| Lava Lamp | <img src="docs/images/matrix-animations/lava-lamp.gif" width="270" alt="Lava Lamp preview"> | Glowing lava blobs drift and merge. |

The previews are rendered from the bundled assets and show the 90×12 source scaled up; the
panel scales them to its reported geometry.

**Clock and speed.** Selecting a clock style leaves media mode. The speed slider shows the
panel-reported value until you set it or upload media. Uploads and media re-applies use
speed 100 until the speed number is set; speed changes are sent to the panel and shown
optimistically, and the protocol does not acknowledge `EA 07`. Persistent playlists and text
rendering are not part of Matrix support yet.

## Examples

**A scene with a saved effect.** Scenes store the effect name, so saved effects work in
scenes with no extra setup:

```yaml
scene:
  - name: Movie night
    entities:
      light.floor_lamp:
        state: "on"
        effect: Movie night
        brightness: 90
```

**A slow, warm animation at sunset:**

```yaml
automation:
  - alias: Sunset glow
    triggers:
      - trigger: sun
        event: sunset
    actions:
      - action: surplife_ble.set_animation
        target:
          entity_id: light.floor_lamp
        data:
          effect: Breathe
          speed: 20
          colors:
            - [255, 80, 0]
            - [255, 20, 60]
```

**Team colors, split in half:**

```yaml
action: surplife_ble.set_segments
target:
  entity_id: light.floor_lamp
data:
  colors:
    - [0, 40, 255]
    - [255, 140, 0]
```

**A drawing that flows to the left:**

```yaml
action: surplife_ble.set_pixels
target:
  entity_id: light.floor_lamp
data:
  colors: [[255, 0, 0], [0, 0, 0], [0, 255, 0], [0, 0, 0], [0, 0, 255], [0, 0, 0]]
  mode: flowing
  direction: left
  speed: 40
```

**An evening playlist:**

```yaml
action: surplife_ble.play_playlist
target:
  entity_id: light.floor_lamp
data:
  steps:
    - effect: Coffee time
      duration: "00:10:00"
    - effect: Starry Night Sky
      duration: 600
    - effect: My wave   # a saved animation
      duration: 300
```

**A GIF on the curtain:**

```yaml
action: media_player.play_media
target:
  entity_id: media_player.curtain_screen
data:
  media_content_id: https://example.com/snow.gif
  media_content_type: image/gif
```

## Automation triggers and conditions

The light's device page offers these under **Automations → Add**, alongside Home Assistant's
own light triggers.

| Type | Name | Fires or holds when |
| --- | --- | --- |
| Trigger | Turned on at the light, by a remote or by the app | The light reports it was switched on and Home Assistant didn't send the command. |
| Trigger | Turned off at the light, by a remote or by the app | The same, switched off. |
| Trigger | Changed at the light, by a remote or by the app | Any other change Home Assistant didn't make: color, brightness, effect. |
| Trigger | Effect changed | The light's effect changes, optionally to a chosen one. |
| Condition | Shows an effect | The light currently shows the chosen effect. |

The "at the light" triggers come from state the light reports on its own while Home
Assistant is connected. While disconnected, the idle poll (every 5 minutes by default, see
[Options](#options)) catches the light being switched on or off, but not other changes. The
**External change** event entity records the same changes, so they show in the logbook and
can be used as an entity trigger.

Home Assistant already covers the rest; this integration doesn't duplicate it:

- **Light on, off or brightness:** the light's own device triggers (*turned on*, *turned
  off*, *brightness changed*) and conditions (*is on*, *is off*), or a state trigger.
- **A curtain animation playing or stopped:** the Screen media player's device triggers and
  conditions (*playing*, *idle*, *off*).
- **Animation speed:** a numeric state trigger on the Animation speed number.

```yaml
automation:
  - alias: "Lamp switched on by the remote: dim the room lights"
    triggers:
      - trigger: device
        domain: surplife_ble
        device_id: YOUR_DEVICE_ID
        type: external_turned_on
    actions:
      - action: light.turn_on
        target:
          area_id: living_room
        data:
          brightness_pct: 30
```

## Actions reference

All actions target a Surplife BLE light entity. Developer tools → Actions shows every field
with a description.

| Action | Lights | What it does |
| --- | --- | --- |
| `surplife_ble.set_segments` | Segment lamps | One color per segment; a shorter list is spread evenly. Optional `brightness` (1–255). |
| `surplife_ble.set_animation` | Segment lamps | A built-in animation with optional `speed`, `density`, `direction` (right, left, open, close), `colors`, `background_color` and `brightness`. Leaving a field out keeps the running animation's value. |
| `surplife_ble.set_pixels` | Segment lamps | One color per LED point (`colors`, spread evenly when shorter), played in a `mode` (static, flowing, twinkling_stars_strobe/twinkle/breathe, stars_wink_strobe/twinkle/breathe, accumulate) with `direction`, `density`, `speed` and `brightness`. |
| `surplife_ble.play_playlist` | Segment lamps | Up to 16 `steps`, each an `effect` (an app scene, a built-in animation or a saved animation) and a `duration` (seconds or HH:MM:SS). The lamp loops through them. Optional `brightness`. |
| `surplife_ble.save_effect` | Segment lamps, curtains | Save the current look, or a curtain picture (`source`), under `name`. |
| `surplife_ble.play_effect` | Segment lamps, curtains | Play a saved effect; `force_upload` re-uploads a curtain picture. |
| `surplife_ble.delete_effect` | Segment lamps, curtains | Delete a saved effect. |
| `surplife_ble.upload_animation` | Curtains | Upload a picture or GIF (`path` or `url`) unless already in flash (or `force_upload: true`), with `speed`, `brightness`, `mode`, `controller_side`, `flip`, `max_frames` and `resample`. |
| `surplife_ble.play_animation` | Curtains | Play what is stored in the curtain, with `mode`, `speed` and `brightness`. |

## Options

Click **Configure** on the light (**Settings → Devices & services → Surplife BLE**). Changes
apply at once, without a reload.

| Option | Default | What it does |
| --- | --- | --- |
| Idle disconnect delay | 30 s | Disconnect this long after the last command, which frees the Bluetooth slot and lets the Surplife app connect. `0` stays connected and polls every 15 seconds. |
| Idle poll interval | 5 min | While disconnected, reconnect this often to read the light's state, so changes from the app, a remote or a power cut show up. `0` turns it off. |
| Strip color order | RGB (normal) | For a light whose controller drives the channels in the wrong order, so red comes out green. Pick the pair that is swapped and colors come out right, on every codec and including presets, animations and saved app scenes. Not offered for curtains, which have their own color gains below. |
| Controller side, Upside down, color gains, gamma | — | Curtains only, see [Curtain lights](#curtain-lights). |
| Matrix image scaling | fill | Matrix only: `fill` crops, `fit` adds black bars, `stretch` resizes to the panel grid. |
| Re-apply last media on reconnect | off | Matrix only: cache the last encoded GIF in memory and upload/activate it after a reconnect. |

The trade-off: the first command after an idle disconnect has to reconnect first, which takes
1–2 seconds with a good signal and up to 30 with a weak one. If that's too slow, move a
Bluetooth proxy closer or set the delay to `0`.

## Known limitations

- **One controller at a time.** The light accepts one Bluetooth connection. Home Assistant
  lets go 30 seconds after the last command (by default); close the Surplife app before using
  Home Assistant. Matrix panels keep their connection open and permanently hold one
  connection slot while Home Assistant runs.
- **Changes made in the app show up late**: on the next command or idle poll (every 5
  minutes by default), or within 15 seconds with the disconnect delay at `0`. While Home
  Assistant is connected, it also applies any state the light sends on its own (for example
  after a remote control press), if the light sends one.
- **"Assumed" state.** If the lamp doesn't confirm a command, the state shows as assumed
  until the next poll confirms it (at most a few seconds).
- **Brightness in color mode resends the color**, because the lamp has no separate
  brightness command there.
- **Saved effects can't capture what the app set.** The lamp doesn't report it.
- **"Strip color order" doesn't reach the remote control.** It corrects what Home
  Assistant sends and reads, not what the controller does on its own. The lasting fix
  is to set the LED order in the Surplife app, which this integration deliberately
  doesn't write (see [`docs/protocol-apk-1.6.5.md`](docs/protocol-apk-1.6.5.md) §6.2).

## Troubleshooting

<details>
<summary>The light isn't discovered</summary>

- Check that it is on and in range of an adapter or proxy.
- Check that Bluetooth works in Home Assistant: **Settings → Devices & services →
  Bluetooth** should list your adapter or proxy.
- Close the Surplife app; while it is connected the light may stop advertising.
- Add it by address instead (see [Setup](#setup)).

</details>

<details>
<summary>Commands are slow or fail</summary>

- The first command after an idle disconnect reconnects first; see [Options](#options).
- Move a Bluetooth proxy closer, or reduce the number of other Bluetooth connections on the
  same proxy (an ESP32 proxy has a few connection slots).
- If the light keeps going unavailable, check the proxy itself. A proxy that drops off Wi-Fi
  drops the light with it. Aim for a Wi-Fi signal of −65 dBm or better at the proxy. ESPHome's
  `uptime`, `wifi_signal` and `debug` sensors show whether it is rebooting or just losing
  Wi-Fi. Raising a proxy or moving it closer to the light can gain 10 dB or more.
- Power-cycle the light, then reload the integration.

</details>

<details>
<summary>A repair issue appeared</summary>

The integration raises these under **Settings → Repairs**. Each clears itself once the cause
is gone.

- **No connectable Bluetooth adapter or proxy:** Home Assistant only has passive scanners.
  Add an adapter or an ESPHome Bluetooth proxy with active connections.
- **The light is only heard by a passive scanner:** move a connectable proxy in range of the
  light.
- **Out of Bluetooth connection slots:** the proxy is holding its maximum number of
  connections. Free one, or add another proxy.
- **Unknown product:** the light advertises a product ID this version doesn't know. It may
  work as a basic light; please [report it](#reporting-a-problem) with diagnostics.

</details>

<details>
<summary>The color is wrong after a restart</summary>

The integration reads the light's state on start-up. If the light is out of reach, the state
stays empty until the next successful poll or command. Set a color from Home Assistant to
refresh it.

</details>

### Reporting a problem

Please open an [issue](https://github.com/NathanBland/ha-surplife-ble/issues) with:

1. **Diagnostics:** on the device page, ⋮ → **Download diagnostics**. They contain the
   product ID and protocol, and no personal data beyond the light's Bluetooth address.
2. **A debug log**, if you can. Add this to `configuration.yaml`, restart, reproduce the
   problem, then download the log from **Settings → System → Logs**:

   ```yaml
   logger:
     logs:
       custom_components.surplife_ble: debug
   ```

## Removing the integration

1. Go to **Settings → Devices & services → Surplife BLE**.
2. On each light's entry, click **⋮ → Delete**. Its saved effects and repair issues are
   removed with it. The light itself keeps its last state.
3. To remove the integration's files, open **HACS**, find **Surplife BLE**, click **⋮ →
   Remove**, then restart Home Assistant. For a manual install, delete
   `custom_components/surplife_ble`.

## Contributing and development

Pull requests are welcome. The repository also has `ble-rgb`, a command-line tool for
exploring the lights' protocol. See [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for setup,
tests and the protocol investigation workflow.

## Copyright notices

- Project code and documentation: Copyright (c) 2026 Nathan Bland. Released under the MIT
  license; see [LICENSE](LICENSE).
- Matrix protocol framing, initialization, upload state machine, GIF safety encoder, and the
  `Ambient cyberpunk` and `CYBE glitch` animations are based on
  [dsalaj/surplife-matrix-ble](https://github.com/dsalaj/surplife-matrix-ble) (MIT):
  Copyright (c) 2026 Darjan Salaj.
- Matrix animation modifications and additional animations: Copyright (c) 2026 Philipp
  Deppenwiese.
- The 16-bit sequence framing and protocol notes for 96x16 sibling panels are based on
  [lambdafu/surplife](https://github.com/lambdafu/surplife) (MIT): Copyright (c) 2026 Marcus
  Brinkmann.
- Curtain support is based on [Olliver Schinagl's curtain work](https://github.com/oliv3r/ha-surplife-ble)
  (branch `iotbt-curtain-c2`, MIT).
- Protocol research acknowledgements: `lightinglibs/flux_led` (LGPL-3.0),
  `Bluetooth-Devices/led-ble`, `rabidpaperclip/magichome2-ble` (MIT), and
  `8none1/lednetwf_ble` (MIT).

A packaged copy of the third-party notices ships with the integration in
`custom_components/surplife_ble/THIRD_PARTY_NOTICES.md`. The MIT License below applies to
this project and the MIT-licensed portions above:

```text
MIT License

Copyright (c) 2026 Nathan Bland
Copyright (c) 2026 Darjan Salaj
Copyright (c) 2026 Philipp Deppenwiese
Copyright (c) 2026 Marcus Brinkmann

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

This project is not affiliated with, endorsed by or connected to Surplife, MagicHome or
MIHEAL. All product names and trademarks belong to their owners.
