"""State the lamp pushes on its own, and device details from its advertisement."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fake_homeassistant import FakeStore, install
from test_library import segment_light

from custom_components.surplife_ble.core.advert import parse_service_data

# A product 170 lamp (from home-assistant/core#152566) and the 0xC2 curtain.
LAMP_170 = bytes.fromhex("56070865f0a1391000aa5f0b010d")
CURTAIN = bytes.fromhex("80070865f01b143700c20e030105")
UUID = "00005a02-0000-1000-8000-00805f9b34fb"


@pytest.fixture
def ha(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setattr(FakeStore, "saved", {})
    return install(monkeypatch)


def test_service_data_gives_the_product() -> None:
    info = parse_service_data({UUID: LAMP_170}, "08:65:F0:A1:39:10")
    assert info is not None
    assert (info.product_id, info.firmware_version, info.led_version) == (170, 0x5F, 0x0B)
    assert info.version_label == "BT.5F.00AA.0B"
    curtain = parse_service_data({"00005a00-0000-1000-8000-00805f9b34fb": CURTAIN})
    assert curtain is not None and curtain.product_id == 0xC2


def test_service_data_must_be_the_lamps_own() -> None:
    # Another device's MAC, another vendor's UUID, or a short payload: not a lamp.
    assert parse_service_data({UUID: LAMP_170}, "08:65:F0:96:30:4F") is None
    assert parse_service_data({"0000fef3-0000-1000-8000-00805f9b34fb": LAMP_170}) is None
    assert parse_service_data({UUID: LAMP_170[:11]}) is None
    assert parse_service_data({}) is None


def _push(fake, state: bytes) -> None:
    fake.state = state
    fake.callbacks[fake.notify.uuid](fake.notify, bytearray(state))


def _with_power(state: bytes, on: bool) -> bytes:
    changed = bytearray(state)
    changed[6] = 0x23 if on else 0x24
    return bytes(changed)


@pytest.mark.asyncio
async def test_pushed_state_updates_home_assistant(ha: SimpleNamespace, tmp_path: Path) -> None:
    coordinator, fake, _light = await segment_light(ha, tmp_path)
    assert coordinator.data.power
    coordinator._push_quiet_until = 0.0

    _push(fake, _with_power(fake.state, False))
    assert coordinator.data.power is False
    assert coordinator.client.state.power is False

    _push(fake, _with_power(fake.state, True))
    assert coordinator.data.power is True


@pytest.mark.asyncio
async def test_pushes_during_or_right_after_an_operation_are_left_to_it(
    ha: SimpleNamespace, tmp_path: Path
) -> None:
    coordinator, fake, _light = await segment_light(ha, tmp_path)
    original = fake.state

    # Just after a poll: a late reply, not a push.
    await coordinator._async_update_data()
    _push(fake, _with_power(original, False))
    assert coordinator.data.power is True

    coordinator._push_quiet_until = 0.0
    async with coordinator._operation_lock:
        _push(fake, _with_power(original, False))
    assert coordinator.data.power is True

    # Frames that aren't a state of the resolved codec are ignored.
    fake.callbacks[fake.notify.uuid](fake.notify, bytearray(b"\x01\x02\x03"))
    assert coordinator.data.power is True


@pytest.mark.asyncio
async def test_advertisement_fills_in_the_firmware(ha: SimpleNamespace, tmp_path: Path) -> None:
    coordinator, _fake, light = await segment_light(ha, tmp_path)
    coordinator.address = mac = "08:65:F0:96:30:4F"
    payload = LAMP_170[:2] + bytes(int(part, 16) for part in mac.split(":")) + LAMP_170[8:]
    advertisement = SimpleNamespace(service_data={UUID: payload})
    coordinator.async_set_ble_device(coordinator._ble_device, advertisement)
    assert coordinator.advert_info is not None and coordinator.advert_info.product_id == 170
    light._async_update_attrs()
    assert light._attr_device_info["sw_version"] == "BT.5F.00AA.0B"
    assert light._attr_device_info["model"].startswith("MIHEAL DX23012")


def test_a_malformed_address_skips_the_mac_check() -> None:
    # Not six parts, or not hexadecimal: there is no MAC to compare the payload with.
    assert parse_service_data({UUID: LAMP_170}, "08:65:F0") is not None
    assert parse_service_data({UUID: LAMP_170}, "ZZ:65:F0:A1:39:10") is not None
