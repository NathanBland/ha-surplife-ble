"""Real Home Assistant tests for Matrix config flow, entities, options and unload."""

from __future__ import annotations

import io
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from bleak.backends.scanner import AdvertisementData
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from PIL import Image
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_matrix_client import FakeBleak

from custom_components.surplife_ble import animation
from custom_components.surplife_ble.const import (
    CONF_DEVICE_TYPE,
    CONF_MATRIX_HEIGHT,
    CONF_MATRIX_PRODUCT_ID,
    CONF_MATRIX_REAPPLY_MEDIA,
    CONF_MATRIX_SCALE_MODE,
    CONF_MATRIX_WIDTH,
    DEVICE_TYPE_MATRIX,
    DOMAIN,
)
from custom_components.surplife_ble.core.matrix_protocol import MatrixStatus
from custom_components.surplife_ble.diagnostics import async_get_config_entry_diagnostics

from .conftest import ADDRESS, BLE_DEVICE, setup
from .test_config_flow import service_info

NEW_ADDRESS = "08:65:F0:A1:39:10"


def _entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Matrix panel",
        unique_id=ADDRESS,
        data={
            CONF_ADDRESS: ADDRESS,
            CONF_DEVICE_TYPE: DEVICE_TYPE_MATRIX,
            CONF_MATRIX_WIDTH: 32,
            CONF_MATRIX_HEIGHT: 16,
            CONF_MATRIX_PRODUCT_ID: 0x0205,
        },
    )
    entry.add_to_hass(hass)
    return entry


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 20), (255, 0, 0)).save(buffer, format="PNG")
    return buffer.getvalue()


def _entities(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str]:
    registry = er.async_get(hass)
    entities: dict[str, str] = {}
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        entities.setdefault(entity.domain, entity.entity_id)
    return entities


async def test_matrix_full_ha_entities_services_options_and_unload(
    hass: HomeAssistant,
    ble_route: dict[str, Any],
) -> None:
    entry = _entry(hass)
    fake = FakeBleak()

    async def connect(*_args: Any, **_kwargs: Any) -> FakeBleak:
        return fake

    with (
        patch("custom_components.surplife_ble.coordinator.establish_connection", connect),
        patch("custom_components.surplife_ble.config_flow._probe_matrix_device") as probe,
    ):
        await setup(hass, entry)
    probe.assert_not_called()

    coordinator = entry.runtime_data.coordinator
    coordinator._matrix_sleep = AsyncMock(return_value=None)
    service_uuid = "00005a02-0000-1000-8000-00805f9b34fb"
    payload = (
        bytes.fromhex("8108")
        + bytes.fromhex(ADDRESS.replace(":", ""))
        + bytes.fromhex("00dd4a060380")
    )
    advertisement = AdvertisementData(
        local_name="IOTBT905",
        manufacturer_data={},
        service_data={service_uuid: payload},
        service_uuids=[],
        tx_power=None,
        rssi=-60,
        platform_data=(),
    )
    coordinator.async_set_ble_device(BLE_DEVICE, advertisement)
    assert (
        ir.async_get(hass).async_get_issue(DOMAIN, f"unsupported_product_{entry.entry_id}") is None
    )
    assert entry.state is ConfigEntryState.LOADED
    assert coordinator.is_matrix
    assert coordinator.matrix_grid_size == (32, 16)
    entities = _entities(hass, entry)
    assert {"light", "media_player", "number", "select"} <= set(entities)
    assert "image" not in entities
    registry = er.async_get(hass)
    select_entities = [
        item
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.domain == "select"
    ]
    assert len(select_entities) == 2
    animation_id = next(
        item.entity_id for item in select_entities if item.unique_id.endswith("_matrix_animation")
    )
    coordinator._async_fire_external_change = lambda _kind: None  # type: ignore[method-assign]

    light_state = hass.states.get(entities["light"])
    assert light_state is not None
    assert light_state.state == "on"
    assert light_state.attributes["color_mode"] == "brightness"

    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": entities["light"], "brightness": 128},
        blocking=True,
    )
    await hass.services.async_call(
        "light", "turn_off", {"entity_id": entities["light"]}, blocking=True
    )
    assert coordinator.data.power is False
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": entities["light"], "brightness": 128}, blocking=True
    )
    assert coordinator.data.power is True
    assert coordinator.data.brightness == pytest.approx(128, abs=2)

    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": entities["number"], "value": 77},
        blocking=True,
    )
    assert coordinator.matrix_speed == 77

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entities["select"], "option": "4"},
        blocking=True,
    )
    assert coordinator.matrix_clock_style == 4
    assert hass.states.get(entities["select"]).state == "4"  # type: ignore[union-attr]

    with patch.object(
        animation,
        "async_resolve_media",
        AsyncMock(return_value=animation.AnimationSource(_png(), "red.png")),
    ):
        await hass.services.async_call(
            "media_player",
            "play_media",
            {
                "entity_id": entities["media_player"],
                "media_content_type": "image/png",
                "media_content_id": "test",
            },
            blocking=True,
        )
    assert coordinator.matrix_media_active
    assert coordinator.matrix_media_title == "red.png"
    await hass.async_block_till_done()
    assert hass.states.get(entities["media_player"]).state == "playing"  # type: ignore[union-attr]

    screen = hass.data["media_player"].get_entity(entities["media_player"])
    assert screen is not None
    with pytest.raises(ServiceValidationError):
        await screen.async_play_media("video/mp4", "bad")
    with (
        patch.object(
            animation,
            "async_resolve_media",
            AsyncMock(return_value=animation.AnimationSource(_png(), "red.png")),
        ),
        patch.object(
            coordinator,
            "async_upload_matrix_media",
            AsyncMock(side_effect=RuntimeError("upload failed")),
        ),
        pytest.raises(HomeAssistantError),
    ):
        await screen.async_play_media("image/png", "bad")
    await screen.async_browse_media()

    await hass.services.async_call(
        "media_player", "turn_off", {"entity_id": entities["media_player"]}, blocking=True
    )
    await hass.services.async_call(
        "media_player", "turn_on", {"entity_id": entities["media_player"]}, blocking=True
    )
    clock = hass.data["select"].get_entity(entities["select"])
    assert clock is not None
    with pytest.raises(ServiceValidationError):
        await clock.async_select_option("invalid")
    with (
        patch.object(
            coordinator,
            "async_set_matrix_clock",
            AsyncMock(side_effect=RuntimeError("clock failed")),
        ),
        pytest.raises(HomeAssistantError),
    ):
        await clock.async_select_option("2")
    coordinator._matrix_clock_style = 3
    clock._handle_coordinator_update()
    assert clock.current_option == "3"

    animation_select = hass.data["select"].get_entity(animation_id)
    assert animation_select is not None
    assert animation_select.options == [
        "Ambient cyberpunk",
        "CYBE glitch",
        "Wobble rainbow",
        "Rainbow Flow",
        "Rainbow Wave",
        "Rainbow Prism",
        "Rainbow Pulse",
        "Game of Life",
        "Inferno",
        "Plasma Dream",
        "Digital Rain",
        "Warp Starfield",
        "Neon Tunnel",
        "Aurora",
        "Fireworks",
        "Synthwave Grid",
        "Equalizer",
        "Lava Lamp",
    ]
    await animation_select.async_select_option("Rainbow Flow")
    assert coordinator.matrix_media_active
    assert coordinator.matrix_media_title == "Rainbow Flow"
    assert animation_select.current_option == "Rainbow Flow"
    with pytest.raises(ServiceValidationError):
        await animation_select.async_select_option("missing")
    with (
        patch.object(
            coordinator,
            "async_upload_matrix_media",
            AsyncMock(side_effect=RuntimeError("animation failed")),
        ),
        pytest.raises(HomeAssistantError),
    ):
        await animation_select.async_select_option("CYBE glitch")
    coordinator._matrix_media_title = "red.png"
    animation_select._handle_coordinator_update()
    assert animation_select.current_option is None
    coordinator._matrix_media_title = "Rainbow Flow"
    animation_select._handle_coordinator_update()
    assert animation_select.current_option == "Rainbow Flow"
    speed = hass.data["number"].get_entity(entities["number"])
    assert speed is not None
    with (
        patch.object(
            coordinator,
            "async_set_matrix_speed",
            AsyncMock(side_effect=RuntimeError("speed failed")),
        ),
        pytest.raises(HomeAssistantError),
    ):
        await speed.async_set_native_value(20)

    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "reconfigure"

    options_result = await hass.config_entries.options.async_init(entry.entry_id)
    assert options_result["type"] is FlowResultType.FORM
    assert options_result["step_id"] == "matrix"
    assert set(options_result["data_schema"].schema) == {
        CONF_MATRIX_SCALE_MODE,
        CONF_MATRIX_REAPPLY_MEDIA,
    }
    options_result = await hass.config_entries.options.async_configure(
        options_result["flow_id"],
        {CONF_MATRIX_SCALE_MODE: "fit", CONF_MATRIX_REAPPLY_MEDIA: True},
    )
    assert options_result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_MATRIX_SCALE_MODE] == "fit"
    assert entry.options[CONF_MATRIX_REAPPLY_MEDIA] is True
    invalid_options = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            invalid_options["flow_id"],
            {CONF_MATRIX_SCALE_MODE: "invalid", CONF_MATRIX_REAPPLY_MEDIA: False},
        )

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["matrix"]["grid_size"] == [32, 16]
    assert diagnostics["matrix"]["media_title"] == "Rainbow Flow"
    assert diagnostics["matrix"]["reapply_last_media"] is True

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert not coordinator.client.connected


async def test_matrix_reconnect_limit_issue_and_command_recovery(
    hass: HomeAssistant,
    ble_route: dict[str, Any],
) -> None:
    entry = _entry(hass)
    first = FakeBleak()
    recovery = FakeBleak()
    attempts = 0

    async def connect(*_args: Any, **_kwargs: Any) -> FakeBleak:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return first
        if attempts <= 4:
            raise TimeoutError("handshake timed out")
        return recovery

    with patch("custom_components.surplife_ble.coordinator.establish_connection", connect):
        await setup(hass, entry)
        coordinator = entry.runtime_data.coordinator
        coordinator._matrix_sleep = AsyncMock(return_value=None)
        assert attempts == 1
        light_id = _entities(hass, entry)["light"]

        first.is_connected = False
        coordinator.client.mark_disconnected(first)
        task = coordinator._matrix_reconnect_task
        assert task is not None
        await task
        assert attempts == 4
        assert coordinator._matrix_reconnect_stopped is True
        registry = ir.async_get(hass)
        issue = registry.async_get_issue(DOMAIN, f"matrix_reconnect_stopped_{entry.entry_id}")
        assert issue is not None
        assert issue.severity is ir.IssueSeverity.WARNING
        assert issue.translation_placeholders == {
            "name": "Matrix panel",
            "attempts": "3",
        }
        assert coordinator.device_available is True

        await hass.services.async_call(
            "light",
            "turn_off",
            {"entity_id": light_id},
            blocking=True,
        )
        assert attempts == 5
        assert coordinator._matrix_reconnect_stopped is False
        assert (
            registry.async_get_issue(DOMAIN, f"matrix_reconnect_stopped_{entry.entry_id}") is None
        )
        state = hass.states.get(light_id)
        assert state is not None and state.state == "off"
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_matrix_config_flow_probes_and_persists_geometry(
    hass: HomeAssistant,
    ble_route: dict[str, Any],
) -> None:
    fake = FakeBleak()

    async def connect(*_args: Any, **_kwargs: Any) -> FakeBleak:
        return fake

    with patch("bleak_retry_connector.establish_connection", connect):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: "__manual"}
        )
        assert result["step_id"] == "manual"
        with patch("custom_components.surplife_ble.async_setup_entry", return_value=True):
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {
                    CONF_ADDRESS: ADDRESS,
                    CONF_NAME: "Desk matrix",
                    CONF_DEVICE_TYPE: DEVICE_TYPE_MATRIX,
                },
            )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_ADDRESS: ADDRESS,
        CONF_DEVICE_TYPE: DEVICE_TYPE_MATRIX,
        CONF_MATRIX_WIDTH: 32,
        CONF_MATRIX_HEIGHT: 16,
        CONF_MATRIX_PRODUCT_ID: 0x0205,
    }
    assert not fake.is_connected


async def test_matrix_discovery_hint_auto_probes_iotbt905_geometry(
    hass: HomeAssistant,
    ble_route: dict[str, Any],
) -> None:
    fake = FakeBleak(product=0x00DD, width=96, height=16)

    async def connect(*_args: Any, **_kwargs: Any) -> FakeBleak:
        return fake

    service_uuid = "00005a02-0000-1000-8000-00805f9b34fb"
    payload = (
        bytes.fromhex("8108")
        + bytes.fromhex(ADDRESS.replace(":", ""))
        + bytes.fromhex("00dd4a060380")
    )
    info = service_info(
        name="IOTBT905",
        service_data={service_uuid: payload},
    )
    with patch("bleak_retry_connector.establish_connection", connect):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "bluetooth"}, data=info
        )
        assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
        with patch("custom_components.surplife_ble.async_setup_entry", return_value=True):
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {CONF_ADDRESS: ADDRESS, CONF_NAME: "Panel"}
            )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_DEVICE_TYPE] == DEVICE_TYPE_MATRIX
    assert result["data"][CONF_MATRIX_WIDTH] == 96
    assert result["data"][CONF_MATRIX_HEIGHT] == 16
    assert result["data"][CONF_MATRIX_PRODUCT_ID] == 0x00DD


async def test_matrix_reconfigure_refreshes_probed_geometry(
    hass: HomeAssistant,
    ble_route: dict[str, Any],
) -> None:
    entry = _entry(hass)
    status = MatrixStatus(
        power=True,
        brightness=80,
        speed=50,
        width=96,
        height=16,
        product_id=0x00DD,
    )
    result = await entry.start_reconfigure_flow(hass)
    with (
        patch(
            "custom_components.surplife_ble.config_flow._probe_matrix_device",
            AsyncMock(return_value=(None, status)),
        ),
        patch("custom_components.surplife_ble.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: NEW_ADDRESS, CONF_NAME: "Replacement"}
        )
    assert result["type"] is FlowResultType.ABORT
    assert entry.title == "Replacement"
    assert entry.unique_id == NEW_ADDRESS
    assert entry.data[CONF_MATRIX_WIDTH] == 96
    assert entry.data[CONF_MATRIX_HEIGHT] == 16
    assert entry.data[CONF_MATRIX_PRODUCT_ID] == 0x00DD


async def test_matrix_config_flow_reports_not_a_matrix(
    hass: HomeAssistant,
    ble_route: dict[str, Any],
) -> None:
    with patch(
        "custom_components.surplife_ble.config_flow._probe_matrix_device",
        AsyncMock(return_value=("not_a_matrix", None)),
    ):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: "__manual"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_ADDRESS: ADDRESS, CONF_DEVICE_TYPE: DEVICE_TYPE_MATRIX},
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_ADDRESS: "not_a_matrix"}
