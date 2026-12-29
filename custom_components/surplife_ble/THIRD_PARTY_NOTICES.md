# Third-party copyright notices

This integration includes code and animation assets derived from MIT-licensed projects.

## dsalaj/surplife-matrix-ble

Source: https://github.com/dsalaj/surplife-matrix-ble

Copyright (c) 2026 Darjan Salaj
Copyright (c) 2026 Philipp Deppenwiese (modifications and additional animations)

Used by `core/matrix_protocol.py`, `core/matrix_client.py`, `core/matrix_gif.py`, and the
Matrix animation selector. `ambient_cyberpunk.gif` and `cybe_glitch.gif` in
`matrix_animations/` are derived from this project's `animations/` directory and resampled
to 60 frames at 100 ms per frame.

## lambdafu/surplife

Source: https://github.com/lambdafu/surplife

Copyright (c) 2026 Marcus Brinkmann

Protocol documentation and 16-bit sequence framing informed `core/matrix_protocol.py` and
the 96x16 support.

## Olliver Schinagl

Source: https://github.com/oliv3r/ha-surplife-ble (branch `iotbt-curtain-c2`)

Curtain support is based on Olliver Schinagl's curtain work (MIT).

## Protocol research acknowledgements

- `lightinglibs/flux_led` (LGPL-3.0): classic LEDENET checksums, state layouts, and the
  extended `EA 81` state format.
- `Bluetooth-Devices/led-ble`: Home Assistant-oriented BLE LED discovery and protocol
  resolution behavior.
- `rabidpaperclip/magichome2-ble` (MIT): MagicHome2 `FFFF`/`FF01`/`FF02` GATT profile and
  sequence/length BLE envelope.
- `8none1/lednetwf_ble` (MIT): the eight-byte MagicHome2 v0 transport header, JSON-wrapped
  notifications, and the `EA 81 8A 8B` IOTBT state-query candidate.

## MIT License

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
