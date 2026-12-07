"""Saved effects: the HA-free model, the stored library, and the light's services."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import voluptuous as vol
from fake_homeassistant import FakeEntry, FakeHass, FakeStore, HomeAssistantError, install
from test_curtain_ha import gif, make_curtain, make_dx23012

from custom_components.surplife_ble.core import library as core
from custom_components.surplife_ble.core.animations import AnimationCommand

ENTRY_ID = "0123456789abcdef0123456789abcdef"


@pytest.fixture
def ha(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setattr(FakeStore, "saved", {})
    return install(monkeypatch)


# ---------------------------------------------------------------------------
# core/library.py
# ---------------------------------------------------------------------------


def test_animation_params_round_trip() -> None:
    command = AnimationCommand(
        model=9,
        model_expand=0,
        colors=((255, 0, 0), (0, 0, 255)),
        background=(0, 0, 0),
        brightness=60,
        speed=70,
        density=30,
        direction=2,
        name="Wave",
    )
    params = core.animation_params(command)
    assert core.animation_from_params(params) == command
    assert core.animation_from_params(params, name="Party").name == "Party"


@pytest.mark.parametrize(
    "change",
    [
        {"model": 256},
        {"model": True},
        {"colors": []},
        {"colors": [[255, 0]]},
        {"colors": [[0, 0, 0]] * 17},
        {"brightness": 0},
        {"direction": 0},
        {"background": [1, 2, 300]},
    ],
)
def test_animation_params_are_range_checked(change: dict[str, Any]) -> None:
    params = {"model": 9, "colors": [[255, 0, 0]], **change}
    with pytest.raises(core.LibraryError):
        core.animation_from_params(params)


def test_segments_params_round_trip_and_checks() -> None:
    colors = [(255, 0, 0), (0, 255, 0)]
    assert core.segments_from_params(core.segments_params(colors)) == colors
    with pytest.raises(core.LibraryError):
        core.segments_from_params({"colors": [[1, 2, 3, 4]]})


def test_frame_options_round_trip_and_checks() -> None:
    options = core.FrameOptions(speed=20, controller_side="right", flip=True, resample="nearest")
    assert core.FrameOptions.from_dict(options.to_dict()) == options
    assert core.FrameOptions.from_dict({}) == core.FrameOptions()
    assert core.FrameOptions().max_frames is None
    assert core.FrameOptions.from_dict({"max_frames": 128}).max_frames == 128
    for bad in (
        {"controller_side": "top"},
        {"flip": "yes"},
        {"resample": "bicubic"},
        {"max_frames": 394},
        {"max_frames": 0},
        {"speed": 0},
    ):
        with pytest.raises(core.LibraryError):
            core.FrameOptions.from_dict(bad)


def test_names_are_cleaned_and_must_be_new() -> None:
    assert core.check_name("  Party   time ") == "Party time"
    for bad in ("", "   ", "x" * 41, "bad\x00name"):
        with pytest.raises(core.LibraryError):
            core.check_name(bad)
    with pytest.raises(core.LibraryError, match="built-in"):
        core.check_new_name("rainbow", ["Rainbow"], [])
    with pytest.raises(core.LibraryError, match="already exists"):
        core.check_new_name("PARTY", [], ["Party"])
    assert core.check_new_name("Party 2", ["Rainbow"], ["Party"]) == "Party 2"


def test_source_file_name_never_uses_the_user_path() -> None:
    assert core.source_file_name(ENTRY_ID, "../../etc/passwd.GIF") == f"{ENTRY_ID}.gif"
    assert core.source_file_name(ENTRY_ID, "/tmp/evil") == f"{ENTRY_ID}.img"
    assert core.source_file_name(ENTRY_ID, "x.png/../y") == f"{ENTRY_ID}.img"


def test_entry_validation() -> None:
    good = core.LibraryEntry(ENTRY_ID, "Party", core.KIND_SEGMENTS, {"colors": [[1, 2, 3]]})
    assert core.LibraryEntry.from_dict(good.to_dict()) == good
    bad_entries = [
        {**good.to_dict(), "id": "../x"},
        {**good.to_dict(), "kind": "script"},
        {**good.to_dict(), "params": {"colors": "red"}},
        {**good.to_dict(), "kind": core.KIND_FRAMES, "params": {}, "source": "../a.gif"},
        {**good.to_dict(), "kind": core.KIND_FRAMES, "params": {}, "source": None},
    ]
    for raw in bad_entries:
        with pytest.raises(core.LibraryError):
            core.LibraryEntry.from_dict(raw)
    frames = {**good.to_dict(), "kind": core.KIND_FRAMES, "params": {},
              "source": f"{ENTRY_ID}.gif"}  # fmt: skip
    assert core.LibraryEntry.from_dict(frames).source == f"{ENTRY_ID}.gif"


def test_upload_digest_depends_on_payload_boundaries() -> None:
    assert core.upload_digest([b"ab", b"c"]) != core.upload_digest([b"a", b"bc"])
    assert core.upload_digest([b"ab"]) == core.upload_digest([b"ab"])


# ---------------------------------------------------------------------------
# library.py (Home Assistant storage)
# ---------------------------------------------------------------------------


def make_library(ha: SimpleNamespace, tmp_path: Path) -> Any:
    from custom_components.surplife_ble.library import EffectLibrary

    return EffectLibrary(FakeHass(config_dir=str(tmp_path)), ENTRY_ID)


SEGMENTS = {"colors": [[255, 0, 0]]}


@pytest.mark.asyncio
async def test_library_persists_and_reloads(ha: SimpleNamespace, tmp_path: Path) -> None:
    library = make_library(ha, tmp_path)
    await library.async_load()
    party = await library.async_add("Party", core.KIND_SEGMENTS, SEGMENTS, reserved=[])
    await library.async_add("Calm", core.KIND_SEGMENTS, SEGMENTS, reserved=[])
    picture = await library.async_add(
        "Flames", core.KIND_FRAMES, {}, reserved=[], source=b"GIF89a", source_name="fire.gif"
    )
    assert (tmp_path / "surplife_ble" / "library" / ENTRY_ID / picture.source).read_bytes() == (
        b"GIF89a"
    )
    await library.async_set_flash("abc", picture.id)

    again = make_library(ha, tmp_path)
    await again.async_load()
    assert [entry.name for entry in again.entries] == ["Calm", "Flames", "Party"]
    assert again.names([core.KIND_FRAMES]) == ["Flames"]
    assert again.get("party") == party
    assert again.flash_digest == "abc"
    assert again.flash_entry == picture
    assert await again.async_read_source(picture) == b"GIF89a"


@pytest.mark.asyncio
async def test_library_rejects_clashing_names(ha: SimpleNamespace, tmp_path: Path) -> None:
    library = make_library(ha, tmp_path)
    await library.async_add("Party", core.KIND_SEGMENTS, SEGMENTS, reserved=[])
    with pytest.raises(core.LibraryError):
        await library.async_add("party", core.KIND_SEGMENTS, SEGMENTS, reserved=[])
    with pytest.raises(core.LibraryError):
        await library.async_add("Wave", core.KIND_SEGMENTS, SEGMENTS, reserved=["Wave"])
    with pytest.raises(core.LibraryError):
        await library.async_add("Bad", core.KIND_SEGMENTS, {"colors": []}, reserved=[])
    assert library.names(core.KINDS) == ["Party"]


@pytest.mark.asyncio
async def test_library_delete_clears_flash_and_file(ha: SimpleNamespace, tmp_path: Path) -> None:
    library = make_library(ha, tmp_path)
    picture = await library.async_add(
        "Flames", core.KIND_FRAMES, {}, reserved=[], source=b"x", source_name="fire.png"
    )
    await library.async_set_flash("abc", picture.id)
    path = library.folder / picture.source
    assert path.exists()
    await library.async_delete("FLAMES")
    assert not path.exists()
    assert library.flash_entry_id is None
    assert library.flash_digest == "abc"  # the flash still holds it, just unnamed
    with pytest.raises(core.LibraryError):
        await library.async_delete("Flames")


@pytest.mark.asyncio
async def test_library_skips_bad_stored_entries(ha: SimpleNamespace, tmp_path: Path) -> None:
    from custom_components.surplife_ble.library import _storage_key

    good = core.LibraryEntry(ENTRY_ID, "Party", core.KIND_SEGMENTS, SEGMENTS).to_dict()
    FakeStore.saved[_storage_key(ENTRY_ID)] = {
        "entries": [good, {"id": "nope", "name": "Bad"}],
        "flash_entry_id": "f" * 32,
    }
    library = make_library(ha, tmp_path)
    await library.async_load()
    assert library.names(core.KINDS) == ["Party"]
    assert library.flash_entry_id is None


@pytest.mark.asyncio
async def test_remove_library_deletes_storage_and_files(
    ha: SimpleNamespace, tmp_path: Path
) -> None:
    from custom_components.surplife_ble.library import _storage_key, async_remove_library

    library = make_library(ha, tmp_path)
    await library.async_add(
        "Flames", core.KIND_FRAMES, {}, reserved=[], source=b"x", source_name="fire.png"
    )
    assert library.folder.exists()
    await async_remove_library(library.hass, ENTRY_ID)
    assert not library.folder.exists()
    assert _storage_key(ENTRY_ID) not in FakeStore.saved


# ---------------------------------------------------------------------------
# The light entity: segment lamp
# ---------------------------------------------------------------------------


async def segment_light(ha: SimpleNamespace, tmp_path: Path) -> tuple[Any, Any, Any]:
    from custom_components.surplife_ble.library import EffectLibrary

    coordinator, fake = await make_dx23012(ha)
    coordinator.hass = FakeHass(config_dir=str(tmp_path))
    coordinator.library = EffectLibrary(coordinator.hass, ENTRY_ID)
    light = ha.light.SurplifeLight(coordinator, FakeEntry())
    light.hass = coordinator.hass
    return coordinator, fake, light


async def call(light: Any, ha: SimpleNamespace, service: str, **data: Any) -> None:
    schema = getattr(ha.light, f"{service.upper()}_SCHEMA")
    await getattr(light, f"async_{service}")(**vol.Schema(schema)(data))


def sent_e1(fake: Any, command: int) -> bytes:
    return next(
        data for _uuid, data, _ in reversed(fake.writes) if data[8:10] == bytes((0xE1, command))
    )


@pytest.mark.asyncio
async def test_saved_animation_replays_the_full_command(
    ha: SimpleNamespace, tmp_path: Path
) -> None:
    coordinator, fake, light = await segment_light(ha, tmp_path)
    await coordinator.async_set_animation("Wave", speed=80, colors=[(255, 0, 0), (0, 0, 255)])
    original = sent_e1(fake, 0x01)
    await call(light, ha, "save_effect", name="My wave")
    light._async_update_attrs()
    assert "My wave" in light._attr_effect_list

    await light.async_turn_on(rgb_color=(0, 255, 0))
    fake.writes.clear()
    await light.async_turn_on(effect="my WAVE")
    assert sent_e1(fake, 0x01)[10:] == original[10:]
    assert coordinator.animation.name == "My wave"
    light._async_update_attrs()
    assert light._attr_effect == "My wave"


@pytest.mark.asyncio
async def test_saved_segments_replay_and_show_as_the_effect(
    ha: SimpleNamespace, tmp_path: Path
) -> None:
    coordinator, fake, light = await segment_light(ha, tmp_path)
    colors = [(255, 0, 0), (0, 0, 255), (0, 255, 0)]
    await coordinator.async_set_segments(colors, 255)
    await call(light, ha, "save_effect", name="Flag")
    await light.async_turn_on(rgb_color=(255, 255, 255))
    fake.writes.clear()
    await call(light, ha, "play_effect", name="Flag")
    assert sent_e1(fake, 0x03)
    light._async_update_attrs()
    assert light._attr_effect == "Flag"


@pytest.mark.asyncio
async def test_segment_lamp_save_errors(ha: SimpleNamespace, tmp_path: Path) -> None:
    coordinator, _fake, light = await segment_light(ha, tmp_path)
    await light.async_turn_on(white=255)
    with pytest.raises(HomeAssistantError, match="nothing to save"):
        await call(light, ha, "save_effect", name="Bash")
    await coordinator.async_set_animation("Wave")
    with pytest.raises(HomeAssistantError, match="only for curtain"):
        await call(light, ha, "save_effect", name="Bash", source="/x.gif")
    with pytest.raises(HomeAssistantError, match="built-in"):
        await call(light, ha, "save_effect", name="wave")
    with pytest.raises(HomeAssistantError, match="no saved effect"):
        await call(light, ha, "play_effect", name="Nope")


@pytest.mark.asyncio
async def test_delete_effect_removes_it_from_the_list(
    ha: SimpleNamespace, tmp_path: Path
) -> None:
    coordinator, _fake, light = await segment_light(ha, tmp_path)
    await coordinator.async_set_animation("Wave")
    await call(light, ha, "save_effect", name="Bash")
    await call(light, ha, "delete_effect", name="bash")
    light._async_update_attrs()
    assert "Bash" not in light._attr_effect_list
    with pytest.raises(HomeAssistantError, match="no saved effect"):
        await call(light, ha, "delete_effect", name="Bash")


@pytest.mark.asyncio
async def test_lights_without_a_library_refuse_saving(ha: SimpleNamespace) -> None:
    coordinator, _fake = await make_dx23012(ha)
    light = ha.light.SurplifeLight(coordinator, FakeEntry())
    with pytest.raises(HomeAssistantError, match="saved effects need"):
        await call(light, ha, "save_effect", name="Bash")


# ---------------------------------------------------------------------------
# The light entity: curtain
# ---------------------------------------------------------------------------


async def curtain_light(ha: SimpleNamespace, tmp_path: Path) -> tuple[Any, Any, Any]:
    from custom_components.surplife_ble.library import EffectLibrary

    hass = FakeHass(allowed=(str(tmp_path),), config_dir=str(tmp_path / "config"))
    coordinator, fake = await make_curtain(ha, hass)
    coordinator.library = EffectLibrary(hass, ENTRY_ID)
    light = ha.light.SurplifeLight(coordinator, FakeEntry())
    light.hass = hass
    return coordinator, fake, light


def kinds(fake: Any) -> list[str]:
    return [payload[:2].hex() for payload in fake.payloads]


@pytest.mark.asyncio
async def test_curtain_saved_picture_uploads_once_then_only_plays(
    ha: SimpleNamespace, tmp_path: Path
) -> None:
    coordinator, fake, light = await curtain_light(ha, tmp_path)
    path = gif(tmp_path / "fire.gif", [(255, 0, 0), (0, 0, 255)])
    await call(light, ha, "save_effect", name="Flames", source=str(path), speed=30)
    assert fake.payloads == []  # saving never writes the flash
    light._async_update_attrs()
    assert "Flames" in light._attr_effect_list

    await light.async_turn_on(effect="Flames")
    assert kinds(fake)[0] == "ea01"
    assert kinds(fake)[-1] == "e209"
    assert fake.payloads[-1][3] == 30  # the saved speed
    entry = coordinator.library.get("Flames")
    assert coordinator.library.flash_entry_id == entry.id

    fake.payloads.clear()
    await light.async_turn_on(effect="Flames")
    assert kinds(fake) == ["e209"]

    fake.payloads.clear()
    await call(light, ha, "play_effect", name="Flames", force_upload=True)
    assert kinds(fake)[0] == "ea01"


@pytest.mark.asyncio
async def test_curtain_switching_pictures_uploads_again(
    ha: SimpleNamespace, tmp_path: Path
) -> None:
    coordinator, fake, light = await curtain_light(ha, tmp_path)
    red = gif(tmp_path / "red.gif", [(255, 0, 0)])
    blue = gif(tmp_path / "blue.gif", [(0, 0, 255)])
    await call(light, ha, "save_effect", name="Red", source=str(red))
    await call(light, ha, "save_effect", name="Blue", source=str(blue))
    await light.async_turn_on(effect="Red")
    fake.payloads.clear()
    await light.async_turn_on(effect="Blue")
    assert kinds(fake)[0] == "ea01"
    assert coordinator.library.flash_entry.name == "Blue"


@pytest.mark.asyncio
async def test_curtain_saves_the_last_upload(ha: SimpleNamespace, tmp_path: Path) -> None:
    coordinator, fake, light = await curtain_light(ha, tmp_path)
    with pytest.raises(HomeAssistantError, match="nothing to save"):
        await call(light, ha, "save_effect", name="Flames")
    path = gif(tmp_path / "fire.gif", [(255, 0, 0)])
    await light.async_upload_animation(
        **vol.Schema(ha.light.UPLOAD_ANIMATION_SCHEMA)({"path": str(path)})
    )
    await call(light, ha, "save_effect", name="Flames")
    entry = coordinator.library.get("Flames")
    assert entry.kind == core.KIND_FRAMES
    # The flash already holds this picture, so playing it needs no upload.
    fake.payloads.clear()
    await light.async_turn_on(effect="Flames")
    assert kinds(fake) == ["e209"]


@pytest.mark.asyncio
async def test_curtain_rejects_bad_sources(ha: SimpleNamespace, tmp_path: Path) -> None:
    _coordinator, _fake, light = await curtain_light(ha, tmp_path)
    junk = tmp_path / "junk.gif"
    junk.write_bytes(b"not a picture")
    with pytest.raises(HomeAssistantError):
        await call(light, ha, "save_effect", name="Junk", source=str(junk))
    with pytest.raises(HomeAssistantError):
        await call(light, ha, "save_effect", name="Outside", source="/etc/hosts")
    assert light.coordinator.library.entries == []
