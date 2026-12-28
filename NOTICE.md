# Protocol research acknowledgements

This project independently implements packet formats documented by these upstream projects:

- `lightinglibs/flux_led` (LGPL-3.0): classic LEDENET checksums, state layouts, and the
  extended `EA 81` state format.
- `Bluetooth-Devices/led-ble`: Home Assistant-oriented BLE LED discovery and protocol
  resolution behavior.
- `rabidpaperclip/magichome2-ble` (MIT): MagicHome2 `FFFF`/`FF01`/`FF02` GATT profile and
  sequence/length BLE envelope.
- `8none1/lednetwf_ble` (MIT): the eight-byte MagicHome2 v0 transport header, JSON-wrapped
  notifications, and the `EA 81 8A 8B` IOTBT state-query candidate.

The btsnoop/HCI parser in `core/hci.py` is implemented from the btsnoop file format
specification and the Bluetooth Core Specification (ATT/L2CAP layers). No external
snoop-parsing library is used.

The open `flux_led` PR #544 supplies non-authoritative `E1 22` golden packet references.
They remain marked experimental for the DX23012 until verified against physical hardware.

The authoritative DX23012 fixture was captured on 2026-08-26 from device `IOTBT144`.
It uses service `FFFF`, write characteristic `FF01`, notify characteristic `FF02`, and
returns a JSON-wrapped 27-byte `EA 81` state. Its unknown layout is retained without
assigning IOTBT mesh-address/mode bytes to model, firmware, or RGB fields.

## IOTBT matrix panels

Matrix protocol framing, the `EA 81` layout, the upload state machine, and the GIF safety
encoder are based on `dsalaj/surplife-matrix-ble` (MIT, Copyright (c) 2026 Darjan Salaj).
The 16-bit sequence framing and 96x16 sibling-device notes come from `lambdafu/surplife`
(MIT, Copyright (c) 2026 Marcus Brinkmann). Full upstream copyright and permission notices
for installed copies are in `custom_components/surplife_ble/THIRD_PARTY_NOTICES.md`; the
bundled animation directory also carries `matrix_animations/LICENSE`.

The hardware fixture in `tests/test_matrix_protocol.py` was captured from `IOTBT905`
(product `0x00DD`, reporting 96x16) on 2026-12-28. The panel uses 16-bit sequence framing
for requests and response packets beginning with `0x05`.

The bundled files in `custom_components/surplife_ble/matrix_animations/` are derived from
`dsalaj/surplife-matrix-ble` (MIT, Copyright (c) 2026 Darjan Salaj):
`ambient_cyberpunk.gif`, `cybe_glitch.gif` and `test_rainbow.gif` are copied from its
`animations/` directory. `wobble_rainbow.gif` is an additional 60-frame wobbling rainbow
at 100 ms per frame derived from the same rainbow pattern. `game_of_life.gif` and the ten
procedural effects (`inferno.gif`, `plasma.gif`, `digital_rain.gif`, `warp_starfield.gif`,
`neon_tunnel.gif`, `aurora.gif`, `fireworks.gif`, `synthwave_grid.gif`, `equalizer.gif`,
`lava_lamp.gif`) are generated for this repository by
`scripts/generate_matrix_animations.py`. The integration converts the sources dynamically
to the panel geometry and device-safe limits.

## IOTBT curtain (product 0xC2)

The curtain support (`core/curtain_c2.py`, `core/lz4_block.py`, `core/calibration.py`,
`animation.py`, `media_player.py`, `image.py`, `number.py`, `curtain_calibrate.py`, the
curtain tests and `docs/IOTBT_CURTAIN_0xC2_FINDINGS.md`) is ported from Olliver Schinagl's
`oliv3r/ha-surplife-ble` fork (branch `iotbt-curtain-c2`, MIT), which verified the protocol
on hardware. The port reuses this project's framing and connection handling, and limits
image decoding to guard against oversized sources.
