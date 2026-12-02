# Development

This repository includes a standalone `ble-rgb` command-line tool.
Use it to investigate the protocol and to debug.
For protocol details, GATT characteristics, and command formats, see [CAPTURE_WORKFLOW.md](CAPTURE_WORKFLOW.md).
For the verified DX23012 command findings, see [DX23012_PROTOCOL_FINDINGS.md](DX23012_PROTOCOL_FINDINGS.md).

Install the development environment:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[test,reference]'
```

On macOS, grant Bluetooth access to the terminal application that starts Python.
macOS uses a CoreBluetooth UUID in place of a public Bluetooth MAC address.

## Safe investigation workflow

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
See [CAPTURE_WORKFLOW.md](CAPTURE_WORKFLOW.md) for the full workflow.

## Contributing

Pull requests are welcome.
Run `ruff check` and `pytest` before you submit a pull request.

```bash
ruff check .
pytest
```

## Curtain tools

`ble-rgb curtain` talks to IOTBT curtain lights (product 0xC2). Commands that write the
curtain's flash need `--allow-flash-write` and `--allow-curtain-c2`.
`ble-rgb curtain calibrate` helps find the colour gains and gamma for the integration's
options; it never writes the flash. See
[IOTBT_CURTAIN_0xC2_FINDINGS.md](IOTBT_CURTAIN_0xC2_FINDINGS.md) for the protocol.
