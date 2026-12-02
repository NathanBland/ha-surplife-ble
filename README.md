# Surplife BLE

[![hacs_badge](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/integration)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

This integration controls Surplife and MagicHome2 Bluetooth LED lights in Home Assistant.
It supports the MIHEAL DX23012 floor lamp and similar devices that use the IOTBT BLE protocol.

## Features

| Capability | Status |
| --- | --- |
| Power on and off | Verified on DX23012 |
| RGB color | Verified on one DX23012 |
| White brightness | Needs hardware retest |
| Overall brightness | Verified on one DX23012 |
| Per-segment color (`surplife_ble.set_segments`) | Verified on two product 170 lamps |
| Animations (`surplife_ble.set_animation`) | Verified on two product 170 lamps |
| Saved effects (`surplife_ble.save_effect`) | New in 0.4.0, tested on product 170 |
| Curtain lights: power, RGB color, brightness, effects, screen | Verified on one IOTBT437 (product 0xC2) by the fork author; pre-release here |
| State confirmation | Verified on one DX23012 |
| Multiple devices | Supported |
| Automatic discovery | Supported |
| Manual setup | Supported |

## Supported devices

- MIHEAL DX23012 floor lamp with the verified IOTBT state signature
- IOTBT curtain lights (product `0xC2`, 20x20 LEDs); products 172, 173, 174 and 179 are experimental

Other `IOTBT` devices can use different commands. An `IOTBT` name alone does not prove compatibility.

## Requirements

- Home Assistant 2025.3 or later
- A Bluetooth adapter (built-in, USB, or an ESPHome Bluetooth proxy)
- A Surplife or MagicHome2 BLE light that uses the IOTBT protocol

## Installation

### Via HACS

1. Add this repository as a custom repository in HACS. Use the Integration type.
2. Install "Surplife BLE" from HACS.
3. Restart Home Assistant.
4. Add the integration through **Settings → Devices and Services → Add Integration**.
5. Select a discovered device from the list. Or enter the address manually.

### Manual

1. Copy the `custom_components/surplife_ble/` folder into your HA `config/custom_components/` directory.
2. Restart Home Assistant.
3. Add the integration through **Settings → Devices and Services → Add Integration**.

## Configuration

Configure the integration through the UI:

1. Go to **Settings → Devices and Services → Add Integration**.
2. Search for "Surplife BLE".
3. Select a discovered device from the list. Or enter the BLE address manually.

> **Tip:** If discovery does not find your device, use a BLE scanner app to find its address.
> The device advertises as `IOTBT` followed by a short string. For example, `IOTBT144`.

### Connection options

By default, Surplife BLE connects when you send a command and disconnects after **30 seconds** without one. This frees the Bluetooth adapter or ESPHome proxy slot and lets the Surplife app connect while Home Assistant is idle. While disconnected, it reconnects every **5 minutes** to read the light's state, so changes made in the app, with a remote, or by a power cut still show up.

To change this per light, go to **Settings → Devices & Services → Surplife BLE** and select **Configure** on the light's entry:

| Option | Values | Effect |
|---|---|---|
| Idle disconnect delay (seconds) | `1`–`3600` | Disconnect this long after the last command (default `30`). |
| | `0` | Stay connected and poll every 15 seconds. Holds one adapter or proxy slot permanently. |
| Idle poll interval (minutes) | `1`–`1440` | While disconnected, read the light's state this often (default `5`). |
| | `0` | No idle polls. State only updates when Home Assistant sends a command. |

Changes apply immediately, without reloading the integration.

**Trade-off.** The first command after an idle disconnect has to reconnect first. With a strong signal that takes 1–2 seconds. With a weak one it can take 15–30 seconds, because Home Assistant waits 15 seconds on each Bluetooth route that fails before trying the next. If commands after idle are slow, move a Bluetooth proxy closer to the light or set the disconnect delay to `0`.

In on-demand mode the light shows as unavailable when Home Assistant has no connectable Bluetooth route to it, or when idle polls keep failing.

### Per-segment color

Lamps that support segments get two extra controls:

- **Presets.** The main light's **Effect** list has named patterns: Rainbow, Sunset, Ocean,
  Forest, Fire, Aurora, Candy cane and Red / blue. Choose **off** to go back to a single color.
- **Segment lights.** One light entity per segment, named "Segment 1" (top) to "Segment 20" (bottom).
  Each has its own color picker. Segment brightness scales that segment's color, because the lamp has
  one brightness. Changes made together, such as from a scene, go out as one write.
  Turning every segment off turns the lamp off.

The segment lights appear after the integration first reaches the lamp.
The lamp does not report segment colors, so after a restart each segment shows the lamp's single color
until a pattern is set again.

The `surplife_ble.set_segments` action gives each segment of the lamp its own color.
A shorter list is spread evenly, so two colors split the lamp in half.

```yaml
action: surplife_ble.set_segments
target:
  entity_id: light.floor_lamp
data:
  colors:
    - [255, 0, 0]
    - [0, 0, 255]
  brightness: 200
```

The integration asks the lamp for its segment count once and uses 20 if the lamp does not answer.
Brightness changes keep the pattern. A single color or white replaces it.

### Animations

The **Effect** list also has the lamp's built-in animations, decoded from the Surplife app:
Breathe, Alternate breath, Async breathe, Cycle, Sync gradient, Async gradient, Rainbow bridge,
Gradient overlay, Wave, Meteor, Gradient meteor, Comet, Streamer, Running water, Chase,
Horse racing, Building blocks, Faster light, Volcano, Collision, Fireworks, Jump, Sharp flash,
Twinkling stars, Stars wink and Warning. Picking one from the Effect list uses a rainbow
palette at speed 50.

The `surplife_ble.set_animation` action sets the speed, density, direction (right, left,
open or close) and colors yourself. Options you leave out keep the running animation's values.

```yaml
action: surplife_ble.set_animation
target:
  entity_id: light.floor_lamp
data:
  effect: Breathe
  speed: 30
  colors:
    - [255, 0, 80]
    - [0, 80, 255]
```

Brightness changes resend the animation at the new brightness. A single color, a preset or
white stops it. While an animation runs, the segment lights show as off.
Not every lamp may accept every animation. Alternate breath, Async breathe and the two
gradient effects come from the app's newer effect list.

### Saved effects

Save an effect under your own name and it appears in the light's **Effect** list, so you can
pick it from the dashboard, a scene or an automation. Which effects can be saved depends on the
light:

| Light | What `save_effect` saves |
| --- | --- |
| Segment lamps (product 170) | The running animation with its colors, speed, density and direction, or the current segment colors |
| Curtains | A picture or GIF (`source`), or the last one Home Assistant uploaded, with its upload options |
| Other lights | Nothing; the action reports an error |

```yaml
action: surplife_ble.save_effect
target:
  entity_id: light.floor_lamp
data:
  name: Party
```

```yaml
action: surplife_ble.save_effect
target:
  entity_id: light.curtain
data:
  name: Campfire
  source: /config/www/animations/fire.gif   # a path, http(s) URL or media-source ID
  speed: 40
```

- Turn the light on with `effect: Party`, or use `surplife_ble.play_effect`, to replay it.
  `surplife_ble.delete_effect` removes it.
- Names are up to 40 characters, and must not match a built-in effect or preset (case does not
  matter).
- Saving without a `source` stores what Home Assistant last sent. The lamp cannot report an
  effect that was set in the Surplife app, so start it from Home Assistant first.
- Saved effects are stored in Home Assistant (`.storage/surplife_ble.library.*`, pictures in
  `surplife_ble/library/`), so they are part of backups. Removing the device deletes them.
- **Curtains hold one uploaded animation.** Playing a saved picture uploads it (about 30
  seconds, and a flash write) unless Home Assistant knows it is already in the curtain; then it
  starts at once. If the Surplife app uploaded something since, Home Assistant cannot tell: use
  `play_effect` with `force_upload: true`. Don't switch between saved pictures from a fast
  automation.

### Curtain lights (product 0xC2, experimental)

Curtain support comes from Olliver Schinagl's work and was verified on one `IOTBT437`
(product `0xC2`). Nobody on this project has a curtain, so this release is a pre-release:
please report what works in [issue #2](https://github.com/NathanBland/ha-surplife-ble/issues/2).
Products 172, 173, 174 and 179 use the same app protocol and are enabled too, but are
untested; their diagnostics show `experimental: true`.

A curtain is added like any other device. When the integration recognizes it, one device
holds four entities:

| Entity | What it does |
| --- | --- |
| Light | Power, RGB color and brightness, and the effect list. |
| Screen (media player) | Plays images and GIFs on the 20x20 grid. |
| Screen preview (image) | A 200x200 PNG of the first frame of the last upload. |
| Animation speed (number) | Speed of the stored animation, 1 to 100. |

The Screen, preview and speed entities appear only for curtains. Other devices are unchanged.

**Light.** The curtain is RGB only. It has no white channel. It never reports its color or
brightness, so the integration shows the last values it sent and marks the state as assumed.
Power, effect and animation state are read back from the device. Brightness is sent with every
color, effect and animation command. Changing only the brightness resends the current color,
effect or animation.

**Effects.** The effect list holds `Animation (uploaded)` and `Effect 1` to `Effect 100`.
Effect 1 (a color cycle) and effect 10 (a rainbow fill) are verified. The other IDs are not.
The device accepts any ID, so the list length of 100 is a guess. `Animation (uploaded)` plays
the animation stored in the curtain.

**Screen.** The Screen media player supports play, pause, stop, turn on, turn off, play media
and browse media. Browsing shows images only.

- `play_media` takes an image or GIF from a media source, an `http(s)` URL (5 MB at most), or
  a local file in an allowed directory (`allowlist_external_dirs`). Use media type `image/gif`,
  `image/png` and so on, or `url`. The picture is scaled to 20x20, written to the curtain and
  played with mode 1.
- Play loops the stored animation. Pause holds frame 1 (play mode 2). Stop and turn off power
  the curtain off.
- The media title is the name of the last uploaded file.

**Services.** Both services target a curtain light entity.

```yaml
action: surplife_ble.upload_animation
target:
  entity_id: light.curtain
data:
  path: /config/www/animations/fire.gif   # or url: https://example.com/fire.gif
  speed: 50            # 1-100, default 50
  brightness: 100      # 1-100, default 100
  mode: 1              # default 1, see below
  controller_side: right  # optional: left or right, overrides the device option
  flip: false             # optional: overrides the device option
  max_frames: 128      # default and limit 128
  resample: box        # nearest, box or lanczos
```

```yaml
action: surplife_ble.play_animation
target:
  entity_id: light.curtain
data:
  mode: 1
  speed: 50
  brightness: 100
```

| Play mode | Behavior |
| --- | --- |
| 0 | Loop all frames |
| 1 | Loop all frames (constant). This is the default and what the Surplife app sends |
| 2 and up | Hold frame 1 |

**Controller side and orientation.** The curtain has no front or back. The controller box
hangs on the left or the right, and the curtain may hang upside down. Choose **Configure** on
the curtain and set **Controller side (swap left/right)** to the side the controller is on when
you look at the curtain (default `left`), and turn on **Upside down** if it hangs upside down.
Every upload then comes out the right way round: the Screen media player, the
`upload_animation` service and the preview all use these options. With `left`, image column 0
is the string nearest the controller. With `right`, the columns are reversed, so the picture
is mirrored for the curtain and looks upright. `flip` swaps top and bottom. The
`controller_side` and `flip` fields of `upload_animation` are optional. When you give one, it
overrides the device option for that call only. A change in the options takes effect at once.
The preview image always shows the picture as you see it, not the mirrored data.

**Color calibration.** The curtain stores colors in a coarse format and its LEDs differ from
a screen: green is strong, and partly saturated colors look pale. On the same **Configure** page, set
a gain for red, green and blue (0.0 to 2.0) and a gamma (0.2 to 4.0). The
default of 1.0 changes nothing. The calibration applies to the light's colors and to every
image the service or the Screen uploads, and takes effect at once. It does not apply to
effects or the stored animation. Find good values with `ble-rgb curtain calibrate` (from
the command-line tool in this repository). Tips: use fully saturated colors with one channel at 0 (a good LED orange is
`#FF3C00`, not `#FF7518`), lower the green gain if green is too strong, and raise the gamma to
darken dark tones.

**Limits and flash wear.**

- Every upload writes the curtain's flash memory. The animation then survives power cycles and
  plays without Bluetooth. Do not upload from a fast automation. Use `play_animation` to start
  or restart the stored animation.
- The curtain holds at most 128 frames of 20x20 (102400 bytes). An animation with more frames
  fails with a "too many frames" error. If the device says it is too big, you get a "too big
  for device memory" error.
- Decoding runs in an executor. A 128-frame upload takes about 30 seconds.
- The curtain acknowledges every frame and the integration waits for it before it sends the

## Known limitations

**Color state may show as "assumed" on the first command.**

The integration sends a color command and completes a short state query.
The query prepares the lamp for the next color or brightness command.
If confirmation fails, the integration shows an assumed state and requests a background refresh.
A matching poll confirms the state. The assumed state expires after five seconds.

**Use one controller at a time.**

The lamp accepts one active BLE controller at a time.
With the default 30-second idle disconnect delay, Home Assistant frees its connection 30 seconds after the last command, and the vendor app can connect after that.
Close the vendor app before you control the lamp from Home Assistant.
Changes made elsewhere appear on the next command or idle poll (every 5 minutes by default), or within 15 seconds when the disconnect delay is `0`.

**The first connection can take several seconds.**

The first command after an idle disconnect waits for a new connection: 1–2 seconds with a good signal, up to 30 seconds with a weak one (see [Connection options](#connection-options)).
While the connection stays open (within the disconnect delay, or always when it is `0`),
tests measured later color and brightness commands at approximately 0.1 to 1.5 seconds.

**Brightness in color mode sends the full color command again.**

The device does not accept a standalone brightness command in color mode.
The integration resends the current color with the new brightness value.

## Troubleshooting

### Device not discovered

- Make sure the light is powered on and within Bluetooth range.
- Make sure your Bluetooth adapter works in Home Assistant. Go to **Settings → System → Bluetooth**.
- Enter the address manually. Use a BLE scanner app to find it.
- The device advertises as `IOTBT` followed by a short string. For example, `IOTBT144`.

### Commands do not work

- Power on and power off should always work. If they do not, make sure the device is connected.
- Color changes work on a verified DX23012 state signature.
- An assumed state means that the lamp did not send a matching notification.
- A background refresh confirms or corrects the state.
- If the light does not respond, power cycle it. Then reload the integration.

### State shows the wrong color after a restart

The integration queries the device state on startup.
If the device is not reachable, the state stays empty until the next successful poll or command.
Send a color command from Home Assistant to update the display immediately.

## Development

This repository includes a standalone `ble-rgb` command-line tool.
Use it to investigate the protocol and to debug.
For protocol details, GATT characteristics, and command formats, see [docs/CAPTURE_WORKFLOW.md](docs/CAPTURE_WORKFLOW.md).
For the verified DX23012 command findings, see [docs/DX23012_PROTOCOL_FINDINGS.md](docs/DX23012_PROTOCOL_FINDINGS.md).

Install the development environment:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[test,reference]'
```

On macOS, grant Bluetooth access to the terminal application that starts Python.
macOS uses a CoreBluetooth UUID in place of a public Bluetooth MAC address.

### Safe investigation workflow

Use these commands to investigate the protocol safely:

```bash
ble-rgb scan --duration 15 --json captures/scan.json
ble-rgb inspect --device COREBLUETOOTH-UUID --json captures/gatt.json
ble-rgb probe --device COREBLUETOOTH-UUID --allow-probe-write \
  --jsonl captures/probe.jsonl
```

`inspect` does not write to the device.
`probe` sends known state queries, one at a time, after it subscribes to notifications.
Review the output before you use `on`, `off`, `color`, `white`, or `brightness`.

For an unknown protocol, the safest method is state-diffing.
Set the lamp to known states with the vendor app.
Probe from the computer at each state.
Then compare the states with `ble-rgb diff`.
For automated capture, use `ble-rgb watch` and `ble-rgb analyze`.
See [docs/CAPTURE_WORKFLOW.md](docs/CAPTURE_WORKFLOW.md) for the full workflow.

## Contributing

Pull requests are welcome.
Run `ruff check` and `pytest` before you submit a pull request.

```bash
ruff check .
pytest
```

## License

[MIT](LICENSE). For protocol research sources, see [NOTICE.md](NOTICE.md).
