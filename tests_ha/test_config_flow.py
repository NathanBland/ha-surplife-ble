"""The config flow: discovery, manual entry, reconfigure and options, with every error."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import pytest
from bleak import BleakError
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from habluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import SOURCE_BLUETOOTH, SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.surplife_ble.const import (
    CONF_DISCONNECT_DELAY,
    CONF_IDLE_POLL_INTERVAL,
    DOMAIN,
)

from .conftest import ADDRESS, BLE_DEVICE, setup

NEW_ADDRESS = "08:65:F0:A1:39:10"
UUID = "00005a02-0000-1000-8000-00805f9b34fb"
# A product 170 lamp's service data, carrying ADDRESS.
SERVICE_DATA = (
    bytes.fromhex("5607") + bytes.fromhex(ADDRESS.replace(":", "")) + bytes.fromhex("00aa5f0b010d")
)


def service_info(
    address: str = ADDRESS,
    name: str | None = "IOTBT437",
    service_data: dict[str, bytes] | None = None,
) -> BluetoothServiceInfoBleak:
    data = {UUID: SERVICE_DATA} if service_data is None else service_data
    advertisement = AdvertisementData(
        local_name=name,
        manufacturer_data={},
        service_data=data,
        service_uuids=[],
        tx_power=None,
        rssi=-60,
        platform_data=(),
    )
    return BluetoothServiceInfoBleak(
        name=name or "",
        address=address,
        rssi=-60,
        manufacturer_data={},
        service_data=data,
        service_uuids=[],
        source="local",
        device=BLEDevice(address, name, None),
        advertisement=advertisement,
        connectable=True,
        time=0,
        tx_power=None,
    )


@pytest.fixture
def discovered() -> Generator[list[BluetoothServiceInfoBleak]]:
    found: list[BluetoothServiceInfoBleak] = []
    with patch(
        "custom_components.surplife_ble.config_flow.bluetooth.async_discovered_service_info",
        lambda _hass, *_a, **_k: found,
    ):
        yield found


@pytest.fixture
def connect_error() -> Generator[list[BaseException]]:
    """Errors the next connection attempts raise, in order, before the lamp answers."""
    errors: list[BaseException] = []

    class _Client:
        async def disconnect(self) -> None:
            return None

    async def _connect(*_args: Any, **_kwargs: Any) -> _Client:
        if errors:
            raise errors.pop(0)
        return _Client()

    with patch("bleak_retry_connector.establish_connection", _connect):
        yield errors


async def test_manual_entry_with_no_lamps_around(
    hass: HomeAssistant, ble_route: dict, discovered: list, connect_error: list
) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    assert result["description_placeholders"] == {"discovered_count": "0"}

    # Not heard, then heard but not answering, then it works.
    ble_route["connectable"] = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: ADDRESS, CONF_NAME: "Desk"}
    )
    assert result["errors"] == {CONF_ADDRESS: "device_not_found"}
    ble_route["connectable"] = BLE_DEVICE
    connect_error.extend([TimeoutError(), BleakError("busy")])
    for _ in range(2):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: ADDRESS, CONF_NAME: "Desk"}
        )
        assert result["errors"] == {CONF_ADDRESS: "cannot_connect"}
    with patch("custom_components.surplife_ble.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: f" {ADDRESS.lower()} ", CONF_NAME: " "}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Surplife BLE light"
    assert result["result"].unique_id == ADDRESS


async def test_pick_a_discovered_lamp_or_type_one(
    hass: HomeAssistant, ble_route: dict, discovered: list, connect_error: list
) -> None:
    discovered.extend(
        [
            service_info(),
            service_info("11:22:33:44:55:66", "Fridge", {}),  # not a lamp
            service_info(NEW_ADDRESS, None, {UUID: b"\x00" * 14}),  # matched by its UUID
        ]
    )
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["description_placeholders"] == {"discovered_count": "2"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: "__manual"}
    )
    assert result["step_id"] == "manual"
    ble_route["connectable"] = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: ADDRESS}
    )
    assert result["errors"] == {CONF_ADDRESS: "device_not_found"}
    ble_route["connectable"] = BLE_DEVICE
    with patch("custom_components.surplife_ble.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: ADDRESS, CONF_NAME: "Desk"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Desk"

    # The same lamp a second time.
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: ADDRESS, CONF_NAME: ""}
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: "__manual"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: ADDRESS}
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"


async def test_bluetooth_discovery_names_the_product(
    hass: HomeAssistant, ble_route: dict, discovered: list, connect_error: list
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=service_info()
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    flow = hass.config_entries.flow.async_get(result["flow_id"])
    assert flow["context"]["title_placeholders"]["name"].startswith("IOTBT437: ")
    connect_error.append(TimeoutError())
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: ADDRESS, CONF_NAME: "Desk"}
    )
    assert result["errors"] == {CONF_ADDRESS: "cannot_connect"}
    with patch("custom_components.surplife_ble.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: ADDRESS, CONF_NAME: "Desk"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY

    # Unknown product: the plain name.
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=service_info(NEW_ADDRESS, None, {})
    )
    flow = hass.config_entries.flow.async_get(result["flow_id"])
    assert flow["context"]["title_placeholders"]["name"] == NEW_ADDRESS


async def test_discovery_of_a_configured_lamp_refreshes_it(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: Any
) -> None:
    await setup(hass, entry)
    coordinator = entry.runtime_data.coordinator
    info = service_info()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=info
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"
    assert coordinator._ble_device is info.device
    assert coordinator.advert_info is not None and coordinator.advert_info.product_id == 170


async def test_discovery_retries_a_lamp_waiting_for_a_route(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, lamp: Any
) -> None:
    ble_route["connectable"] = None
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    ble_route["connectable"] = BLE_DEVICE
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_BLUETOOTH}, data=service_info()
    )
    assert result["reason"] == "already_configured"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    await hass.config_entries.async_unload(entry.entry_id)


async def test_reconfigure_renames(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, connect_error: list
) -> None:
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "reconfigure"
    with patch("custom_components.surplife_ble.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: ADDRESS.lower(), CONF_NAME: "Desk"}
        )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    assert entry.title == "Desk" and entry.unique_id == ADDRESS


async def test_reconfigure_moves_a_replaced_lamp(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict, connect_error: list
) -> None:
    devices, entities = dr.async_get(hass), er.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, ADDRESS)}
    )
    main = entities.async_get_or_create("light", DOMAIN, ADDRESS, config_entry=entry)
    speed = entities.async_get_or_create(
        "number", DOMAIN, f"{ADDRESS}_animation_speed", config_entry=entry
    )
    other = entities.async_get_or_create("light", DOMAIN, "something-else", config_entry=entry)
    new_device = BLEDevice(NEW_ADDRESS, "IOTBT999", None)

    result = await entry.start_reconfigure_flow(hass)
    # The new lamp isn't reachable yet.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: NEW_ADDRESS, CONF_NAME: ""}
    )
    assert result["errors"] == {CONF_ADDRESS: "device_not_found"}
    with (
        patch(
            "homeassistant.components.bluetooth.async_ble_device_from_address",
            lambda _h, address, _c=True: new_device if address == NEW_ADDRESS else None,
        ),
        patch("custom_components.surplife_ble.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: NEW_ADDRESS.lower(), CONF_NAME: ""}
        )
    assert result["reason"] == "reconfigure_successful"
    assert entry.unique_id == NEW_ADDRESS and entry.data[CONF_ADDRESS] == NEW_ADDRESS
    assert entry.title == "Floor lamp"
    # Same entity IDs, new unique IDs.
    assert entities.async_get(main.entity_id).unique_id == NEW_ADDRESS
    assert entities.async_get(speed.entity_id).unique_id == f"{NEW_ADDRESS}_animation_speed"
    assert entities.async_get(other.entity_id).unique_id == "something-else"
    moved = devices.async_get(device.id)
    assert moved is not None and moved.identifiers == {(DOMAIN, NEW_ADDRESS)}


async def test_reconfigure_upper_cases_a_legacy_address(
    hass: HomeAssistant, ble_route: dict, connect_error: list
) -> None:
    """An old entry stored its typed address in lower case: renaming keeps its entities."""
    legacy = MockConfigEntry(
        domain=DOMAIN, unique_id=ADDRESS, title="Old", data={CONF_ADDRESS: ADDRESS.lower()}
    )
    legacy.add_to_hass(hass)
    devices, entities = dr.async_get(hass), er.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=legacy.entry_id, identifiers={(DOMAIN, ADDRESS.lower())}
    )
    main = entities.async_get_or_create("light", DOMAIN, ADDRESS.lower(), config_entry=legacy)
    result = await legacy.start_reconfigure_flow(hass)
    with patch("custom_components.surplife_ble.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADDRESS: ADDRESS.lower(), CONF_NAME: "Desk"}
        )
    assert result["reason"] == "reconfigure_successful"
    assert legacy.data[CONF_ADDRESS] == ADDRESS and legacy.title == "Desk"
    assert entities.async_get(main.entity_id).unique_id == ADDRESS
    moved = devices.async_get(device.id)
    assert moved is not None and moved.identifiers == {(DOMAIN, ADDRESS)}


async def test_reconfigure_refuses_another_lights_address(
    hass: HomeAssistant, entry: MockConfigEntry, ble_route: dict
) -> None:
    MockConfigEntry(
        domain=DOMAIN, unique_id=NEW_ADDRESS, data={CONF_ADDRESS: NEW_ADDRESS}
    ).add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADDRESS: NEW_ADDRESS}
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"
    assert entry.unique_id == ADDRESS


async def test_options_for_a_lamp(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_DISCONNECT_DELAY: 30, CONF_IDLE_POLL_INTERVAL: 120}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_DISCONNECT_DELAY] == 30
