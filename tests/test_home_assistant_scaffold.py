from __future__ import annotations

import ast
import json
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
INTEGRATION = ROOT / "custom_components" / "surplife_ble"


def test_manifest_is_local_polling_with_bluetooth_discovery() -> None:
    manifest = json.loads((INTEGRATION / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == "surplife_ble"
    assert manifest["config_flow"] is True
    assert manifest["iot_class"] == "local_polling"
    assert "bluetooth" in manifest
    assert isinstance(manifest["bluetooth"], list)
    assert len(manifest["bluetooth"]) >= 1
    assert "version" in manifest
    assert "codeowners" in manifest
    assert "issue_tracker" in manifest
    assert "bleak-retry-connector" in " ".join(manifest["requirements"])


def test_pillow_requirement_has_no_major_cap() -> None:
    manifest = json.loads((INTEGRATION / "manifest.json").read_text(encoding="utf-8"))
    pillow = next(req for req in manifest["requirements"] if req.startswith("Pillow"))
    assert pillow == "Pillow>=11.3.0"
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "Pillow>=11.3.0" in pyproject["project"]["dependencies"]


def test_home_assistant_modules_parse_without_importing_home_assistant() -> None:
    for path in INTEGRATION.glob("*.py"):
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_translations_match_strings() -> None:
    strings = json.loads((INTEGRATION / "strings.json").read_text(encoding="utf-8"))
    english = json.loads((INTEGRATION / "translations" / "en.json").read_text(encoding="utf-8"))
    assert english == strings


def test_services_yaml_matches_service_strings() -> None:
    services_yaml = (INTEGRATION / "services.yaml").read_text(encoding="utf-8")
    strings = json.loads((INTEGRATION / "strings.json").read_text(encoding="utf-8"))
    services = strings["services"]
    for name, service in services.items():
        assert f"\n{name}:" in f"\n{services_yaml}"
        for field in service["fields"]:
            assert f"    {field}:" in services_yaml


def test_services_yaml_max_frames_matches_the_largest_curtain_limit() -> None:
    from custom_components.surplife_ble.core.products import MAX_CURTAIN_FRAMES

    services_yaml = (INTEGRATION / "services.yaml").read_text(encoding="utf-8")
    blocks = services_yaml.split("\n    max_frames:")[1:]
    assert len(blocks) == 2  # upload_animation and save_effect
    for block in blocks:
        assert f"max: {MAX_CURTAIN_FRAMES}\n" in block.split("\n    resample:")[0]


def _raised_translation_keys() -> set[str]:
    """Translation keys the integration raises, through errors.invalid() or keywords."""
    keys: set[str] = set()
    for path in INTEGRATION.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if name == "invalid" and node.args and isinstance(node.args[0], ast.Constant):
                keys.add(node.args[0].value)
            for keyword in node.keywords:
                if keyword.arg == "translation_key" and isinstance(keyword.value, ast.Constant):
                    keys.add(keyword.value.value)
    return keys


def test_every_raised_error_is_translated() -> None:
    strings = json.loads((INTEGRATION / "strings.json").read_text())
    raised = _raised_translation_keys()
    assert {"command_failed", "invalid_request", "invalid_media", "not_reachable"} <= raised
    assert raised <= set(strings["exceptions"]), raised - set(strings["exceptions"])


def test_icons_cover_every_action() -> None:
    icons = json.loads((INTEGRATION / "icons.json").read_text())
    services = json.loads((INTEGRATION / "strings.json").read_text())["services"]
    assert set(icons["services"]) == set(services)


def test_the_package_imports_without_home_assistant(monkeypatch: pytest.MonkeyPatch) -> None:
    # The bundled library and its CLI import the package where Home Assistant isn't installed.
    import custom_components.surplife_ble as package

    monkeypatch.setitem(sys.modules, "homeassistant.helpers", None)
    assert package._config_schema() is None
