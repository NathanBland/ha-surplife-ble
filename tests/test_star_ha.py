"""Home Assistant behavior for the IOTBT star (product 2): shows, color and brightness (#18)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fake_homeassistant import FakeEntry, ServiceValidationError, install, make_coordinator
from test_client import FakeDevice, FakeIotbtBleakClient

from custom_components.surplife_ble.const import CONF_COLOR_SWAP
from custom_components.surplife_ble.core.animations import ANIMATION_NAMES
from custom_components.surplife_ble.core.client import LightClient
from custom_components.surplife_ble.core.presets import PRESET_NAMES
from custom_components.surplife_ble.core.star_shows import SHOW_NAMES, show_command, show_effect

# The star reported this while a show started from the app (effect 3) played.
STAR_PLAYING_APP_SHOW = "ea810000020723250332000000640000000030010000001e010030"


class FakeStar(FakeIotbtBleakClient):
    """A star that plays the shows and colors it is sent, and reports them back."""

    def __init__(self) -> None:
        super().__init__()
        self.state = bytes.fromhex(STAR_PLAYING_APP_SHOW)

    async def write_gatt_char(self, uuid: str, data: bytes, response: bool | None = None) -> None:
        inner = bytes(data[8:])
        state = bytearray(self.state)
        if inner[:2] == b"\xe1\x21":
            state[7], state[8] = 0x25, inner[4]
        elif inner[:2] == b"\x3b\xa1":
            state[7], state[8] = 0x24, 0x00
            state[11:14] = inner[2:5]
        self.state = bytes(state)
        await super().write_gatt_char(uuid, data, response)

    def sent(self, prefix: bytes) -> list[bytes]:
        """Frames whose command starts with ``prefix``, oldest first."""
        return [data for _uuid, data, _ in self.writes if data[8 : 8 + len(prefix)] == prefix]


@pytest.fixture
def ha(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    return install(monkeypatch)


async def make_star(
    ha: SimpleNamespace,
    options: dict[str, Any] | None = None,
) -> tuple[Any, Any, FakeStar]:
    fake = FakeStar()
    coordinator = make_coordinator(ha, fake, options=options)
    await coordinator.client.connect()
    await coordinator.client.probe(allow_writes=True, response_timeout=0.05)  # fast resolve
    coordinator.data = await coordinator._async_update_data()
    fake.writes.clear()
    light = ha.light.SurplifeLight(coordinator, FakeEntry(options))
    return coordinator, light, fake


@pytest.mark.asyncio
async def test_the_star_offers_only_its_shows(ha: SimpleNamespace) -> None:
    _coordinator, light, _fake = await make_star(ha)
    assert light._attr_effect_list == ["off", *SHOW_NAMES]
    # A show started from the app plays, but its name can't be known.
    assert light._attr_effect is None
    assert light._attr_device_info["model"] == "IOTBT Bethlehem star (product 2)"


@pytest.mark.asyncio
async def test_a_show_plays_and_brightness_replays_it(ha: SimpleNamespace) -> None:
    coordinator, light, fake = await make_star(ha)
    await light.async_turn_on(effect="Fireworks", brightness=128)
    (frame,) = fake.sent(b"\xe1\x21")
    assert frame[7] == 0x0A  # shows go out on command family 0x0A
    assert frame[8 + 3] == 50
    assert coordinator.client.star_show == "Fireworks"
    light._handle_coordinator_update()
    assert light._attr_effect == "Fireworks"

    await light.async_turn_on(brightness=255)
    replayed = fake.sent(b"\xe1\x21")[-1]
    assert replayed[8 + 4] == show_effect("Fireworks")
    assert replayed[8 + 3] == 100


@pytest.mark.asyncio
async def test_a_show_picked_in_the_app_clears_the_name(ha: SimpleNamespace) -> None:
    coordinator, light, fake = await make_star(ha)
    await light.async_turn_on(effect="Fireworks")
    assert show_effect("Tipsy") != show_effect("Fireworks")
    state = bytearray(fake.state)
    state[8] = show_effect("Tipsy")
    fake.state = bytes(state)
    coordinator.data = await coordinator._async_update_data()
    assert coordinator.client.star_show is None
    light._handle_coordinator_update()
    assert light._attr_effect is None
    # Without the show's bytes, a brightness change can't keep it playing.
    with pytest.raises(ServiceValidationError, match="started outside Home Assistant"):
        await light.async_turn_on(brightness=128)


@pytest.mark.asyncio
async def test_brightness_leaves_a_show_from_the_app_alone(ha: SimpleNamespace) -> None:
    _coordinator, light, fake = await make_star(ha)
    with pytest.raises(ServiceValidationError, match="started outside Home Assistant"):
        await light.async_turn_on(brightness=128)
    assert not fake.sent(b"\x3b\xa1")


@pytest.mark.asyncio
async def test_a_color_ends_the_show(ha: SimpleNamespace) -> None:
    coordinator, light, fake = await make_star(ha)
    await light.async_turn_on(effect="Fireworks")
    await light.async_turn_on(rgb_color=(0, 255, 0), brightness=255)
    frame = fake.sent(b"\x3b\xa1")[-1]
    assert frame[7] == 0x0B
    assert frame[8:13].hex() == "3ba13c6464"
    assert coordinator.client.star_show is None
    assert not coordinator.client.state.assumed  # the star reported the color back
    light._handle_coordinator_update()
    assert light._attr_effect == "off"


@pytest.mark.asyncio
async def test_white_on_the_star_is_a_color_with_no_saturation(ha: SimpleNamespace) -> None:
    _coordinator, light, fake = await make_star(ha)
    await light.async_turn_on(white=128)
    assert fake.sent(b"\x3b\xa1")[-1][8:13].hex() == "3ba1000032"
    assert not fake.sent(b"\x3b\xb1")


@pytest.mark.asyncio
@pytest.mark.parametrize("effect", [PRESET_NAMES[0], ANIMATION_NAMES[0], "Not a show"])
async def test_other_effects_dont_reach_the_star(ha: SimpleNamespace, effect: str) -> None:
    _coordinator, light, fake = await make_star(ha)
    with pytest.raises(ServiceValidationError, match="unknown effect"):
        await light.async_turn_on(effect=effect)
    assert not fake.writes


@pytest.mark.asyncio
async def test_only_the_star_plays_shows() -> None:
    client = LightClient(FakeDevice(), client_factory=lambda _device: FakeIotbtBleakClient())  # type: ignore[arg-type]
    async with client:
        await client.probe(allow_writes=True, response_timeout=0.05)
        with pytest.raises(RuntimeError, match="only known for the IOTBT star"):
            await client.play_star_show("Fireworks")


@pytest.mark.asyncio
async def test_a_show_honors_strip_color_swap(ha: SimpleNamespace) -> None:
    _coordinator, light, fake = await make_star(ha, options={CONF_COLOR_SWAP: "rg"})
    await light.async_turn_on(effect="Christmas 2", brightness=255)
    assert fake.sent(b"\xe1\x21")[-1][8:] == show_command("Christmas 2", 100, swap="rg")

    await light.async_turn_on(brightness=128)
    assert fake.sent(b"\xe1\x21")[-1][8:] == show_command("Christmas 2", 50, swap="rg")
