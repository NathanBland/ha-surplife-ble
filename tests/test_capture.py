from __future__ import annotations

import json
from pathlib import Path

import pytest

from custom_components.surplife_ble.core.capture import JsonlCapture, load_replay, write_json
from custom_components.surplife_ble.core.models import TrafficRecord


def test_jsonl_capture_and_guarded_replay(tmp_path) -> None:
    path = tmp_path / "traffic.jsonl"
    capture = JsonlCapture(path)
    capture.write(
        TrafficRecord(
            device_id="device-a",
            direction="tx",
            payload_hex="0102",
            characteristic="ff01",
        )
    )
    capture.write(TrafficRecord(device_id="device-a", direction="rx", payload_hex="0304"))

    records = load_replay(path, "device-a")
    assert len(records) == 1
    assert records[0].payload_hex == "0102"

    with pytest.raises(ValueError, match="does not match"):
        load_replay(path, "device-b")


def test_invalid_replay_hex_is_rejected(tmp_path) -> None:
    path = tmp_path / "invalid.jsonl"
    path.write_text(
        json.dumps({"device_id": "d", "direction": "tx", "payload_hex": "zz"}) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_replay(path, "d")


def test_load_replay_skips_blank_lines_and_write_json_makes_folders(tmp_path: Path) -> None:
    capture = tmp_path / "capture.jsonl"
    capture.write_text(
        "\n" + json.dumps({"direction": "tx", "device_id": "D", "payload_hex": "0102"}) + "\n",
        encoding="utf-8",
    )
    (record,) = load_replay(capture, "D")
    assert record.payload_hex == "0102"

    output = tmp_path / "nested" / "out.json"
    write_json(output, iter([{"a": 1}]))
    assert json.loads(output.read_text(encoding="utf-8")) == [{"a": 1}]
    write_json(output, {"b": 2})
    assert json.loads(output.read_text(encoding="utf-8")) == {"b": 2}
