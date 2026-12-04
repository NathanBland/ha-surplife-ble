"""The saved-effects library of one light, kept in Home Assistant's storage.

Entry metadata lives in ``.storage/surplife_ble.library.<entry_id>``. Curtain pictures
are copied to ``<config>/surplife_ble/library/<entry_id>/<id>.<ext>`` so they are part
of Home Assistant backups. See ``core/library.py`` for the entry kinds.
"""

from __future__ import annotations

import logging
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .core.library import (
    MAX_ENTRIES,
    LibraryEntry,
    LibraryError,
    check_new_name,
    source_file_name,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1


def _storage_key(entry_id: str) -> str:
    return f"{DOMAIN}.library.{entry_id}"


class EffectLibrary:
    """Saved effects of one config entry, plus what is in a curtain's flash."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.folder = Path(hass.config.path(DOMAIN, "library", entry_id))
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, _storage_key(entry_id))
        self._entries: dict[str, LibraryEntry] = {}
        # Fingerprint of the animation in the curtain's flash when Home Assistant wrote
        # it, and the saved effect it came from. An upload from the app makes these
        # stale; ``play_effect`` with ``force_upload`` writes the flash again.
        self.flash_digest: str | None = None
        self.flash_entry_id: str | None = None
        self.is_curtain: bool = False
        self.product_id: int | None = None

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        for raw in data.get("entries", []):
            try:
                entry = LibraryEntry.from_dict(raw)
            except LibraryError as err:
                _LOGGER.warning("Skipping a bad saved effect %r: %s", raw.get("name"), err)
                continue
            self._entries[entry.id] = entry
        digest = data.get("flash_digest")
        self.flash_digest = digest if isinstance(digest, str) else None
        entry_id = data.get("flash_entry_id")
        self.flash_entry_id = entry_id if entry_id in self._entries else None
        self.is_curtain = bool(data.get("is_curtain", False))
        product_id = data.get("product_id")
        self.product_id = product_id if isinstance(product_id, int) else None

    async def _async_save(self) -> None:
        await self._store.async_save(
            {
                "entries": [entry.to_dict() for entry in self._entries.values()],
                "flash_digest": self.flash_digest,
                "flash_entry_id": self.flash_entry_id,
                "is_curtain": self.is_curtain,
                "product_id": self.product_id,
            }
        )

    @property
    def entries(self) -> list[LibraryEntry]:
        return sorted(self._entries.values(), key=lambda entry: entry.name.casefold())

    def names(self, kinds: Iterable[str]) -> list[str]:
        wanted = set(kinds)
        return [entry.name for entry in self.entries if entry.kind in wanted]

    def get(self, name: str) -> LibraryEntry | None:
        folded = name.casefold()
        return next((e for e in self._entries.values() if e.name.casefold() == folded), None)

    async def async_add(
        self,
        name: str,
        kind: str,
        params: dict[str, Any],
        *,
        reserved: Iterable[str],
        source: bytes | None = None,
        source_name: str = "",
    ) -> LibraryEntry:
        """Save a new effect. ``source`` is the picture of a ``frames`` entry."""
        if len(self._entries) >= MAX_ENTRIES:
            raise LibraryError(f"the library is full ({MAX_ENTRIES} effects)")
        clean = check_new_name(name, reserved, (entry.name for entry in self._entries.values()))
        entry_id = uuid.uuid4().hex
        file_name = source_file_name(entry_id, source_name) if source is not None else None
        entry = LibraryEntry(
            id=entry_id,
            name=clean,
            kind=kind,
            params=params,
            created=datetime.now(UTC).isoformat(timespec="seconds"),
            source=file_name,
        )
        entry.validate()
        if source is not None and file_name is not None:
            await self.hass.async_add_executor_job(self._write_file, file_name, source)
        self._entries[entry.id] = entry
        await self._async_save()
        return entry

    async def async_delete(self, name: str) -> LibraryEntry:
        entry = self.get(name)
        if entry is None:
            raise LibraryError(f"no saved effect called {name!r}")
        del self._entries[entry.id]
        if self.flash_entry_id == entry.id:
            self.flash_entry_id = None
        if entry.source:
            await self.hass.async_add_executor_job(self._remove_file, entry.source)
        await self._async_save()
        return entry

    async def async_read_source(self, entry: LibraryEntry) -> bytes:
        if not entry.source:
            raise LibraryError(f"{entry.name!r} has no picture")
        try:
            return await self.hass.async_add_executor_job(
                (self.folder / entry.source).read_bytes
            )
        except OSError as err:
            raise LibraryError(f"the picture of {entry.name!r} is missing: {err}") from err

    @property
    def flash_entry(self) -> LibraryEntry | None:
        """The saved effect in the curtain's flash, as far as Home Assistant knows."""
        return self._entries.get(self.flash_entry_id) if self.flash_entry_id else None

    async def async_set_flash(self, digest: str | None, entry_id: str | None = None) -> None:
        """Record what Home Assistant just wrote to the curtain's flash."""
        if (digest, entry_id) != (self.flash_digest, self.flash_entry_id):
            self.flash_digest = digest
            self.flash_entry_id = entry_id
            await self._async_save()

    async def async_set_device_info(
        self, *, is_curtain: bool, product_id: int | None
    ) -> None:
        """Persist whether this device is a curtain so entities load before first BLE poll."""
        if (is_curtain, product_id) != (self.is_curtain, self.product_id):
            self.is_curtain = is_curtain
            self.product_id = product_id
            await self._async_save()

    def _write_file(self, file_name: str, data: bytes) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / file_name).write_bytes(data)

    def _remove_file(self, file_name: str) -> None:
        (self.folder / file_name).unlink(missing_ok=True)


async def async_remove_library(hass: HomeAssistant, entry_id: str) -> None:
    """Delete the stored library and pictures of a removed config entry."""
    await Store(hass, STORAGE_VERSION, _storage_key(entry_id)).async_remove()
    folder = Path(hass.config.path(DOMAIN, "library", entry_id))
    await hass.async_add_executor_job(shutil.rmtree, folder, True)
