"""Diagnostics support for Surplife BLE."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant

from .coordinator import SurplifeConfigEntry

# The address is the light's MAC; the title often names a room.
TO_REDACT = {CONF_ADDRESS, "title", "unique_id"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SurplifeConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry, without the light's address or name."""
    return async_redact_data(_diagnostics(entry), TO_REDACT)


def _entry_info(entry: SurplifeConfigEntry) -> dict[str, Any]:
    return {
        "title": entry.title,
        "unique_id": entry.unique_id,
        "address": entry.data.get(CONF_ADDRESS),
        "version": entry.version,
        "options": dict(entry.options),
    }


def _without_address(text: str | None, address: str | None) -> str | None:
    """Drop the light's MAC from a message (setup errors name it)."""
    if not text or not address:
        return text
    return re.sub(re.escape(address), "**REDACTED**", text, flags=re.IGNORECASE)


def _diagnostics(entry: SurplifeConfigEntry) -> dict[str, Any]:
    runtime_data = getattr(entry, "runtime_data", None)
    if runtime_data is None:
        # Setup hasn't finished (often: the light isn't reachable yet), so there is
        # no coordinator to read. Say why instead of failing the download.
        return {
            "entry": _entry_info(entry),
            "setup_state": entry.state.value,
            "setup_error": _without_address(entry.reason, entry.data.get(CONF_ADDRESS)),
        }
    coordinator = runtime_data.coordinator
    state = coordinator.data
    return {
        "entry": _entry_info(entry),
        "setup_state": entry.state.value,
        "connection_mode": "persistent" if coordinator.keep_connected else "on_demand",
        "disconnect_delay": coordinator.disconnect_delay,
        "idle_poll_interval": coordinator.idle_poll_minutes,
        "connected": coordinator.client is not None and coordinator.client.connected,
        "state": {
            "power": state.power if state else None,
            "brightness": state.brightness if state else None,
            "rgb": list(state.rgb) if state and state.rgb else None,
            "white": state.white if state else None,
            "assumed": state.assumed if state else None,
            "raw_hex": state.raw_hex if state else None,
            "led_count": state.led_count if state else None,
            "model_num": state.model_num if state else None,
            "firmware_version": state.firmware_version if state else None,
            "product_id": state.product_id if state else None,
            "mode": state.mode if state else None,
            "effect": state.effect if state else None,
            "play_mode": state.play_mode if state else None,
            "speed": state.speed if state else None,
            "segment_mode": state.segment_mode if state else None,
            "pixel_mode": state.pixel_mode if state else None,
        },
        "curtain": coordinator.is_curtain,
        "matrix": (
            {
                "grid_size": list(coordinator.matrix_grid_size),
                "speed": coordinator.matrix_speed,
                "clock_style": coordinator.matrix_clock_style,
                "media_title": coordinator.matrix_media_title,
                "media_active": coordinator.matrix_media_active,
                "has_cached_media": coordinator.matrix_has_cached_media,
                "scale_mode": coordinator.matrix_scale_mode,
                "reapply_last_media": coordinator.matrix_reapply_media,
            }
            if coordinator.is_matrix
            else None
        ),
        "advertisement": {
            "product_id": coordinator.advert_info.product_id,
            "firmware_version": coordinator.advert_info.firmware_version,
            "led_version": coordinator.advert_info.led_version,
        }
        if coordinator.advert_info
        else None,
        "strip_profile": coordinator.client.strip_profile.to_dict()
        if coordinator.client and coordinator.client.strip_profile
        else None,
        "segment_colors": [list(rgb) for rgb in coordinator.client.segments]
        if coordinator.client and coordinator.client.segments
        else None,
        "resolution": {
            "codec": coordinator.client.resolution.codec
            if coordinator.client and coordinator.client.resolution
            else None,
            "transport": coordinator.client.resolution.transport
            if coordinator.client and coordinator.client.resolution
            else None,
            "repeatable": coordinator.client.resolution.repeatable
            if coordinator.client and coordinator.client.resolution
            else None,
            "experimental": "experimental" in coordinator.client.resolution.capabilities
            if coordinator.client and coordinator.client.resolution
            else None,
            "notes": list(coordinator.client.resolution.notes)
            if coordinator.client and coordinator.client.resolution
            else None,
        }
        if coordinator.client and coordinator.client.resolution
        else None,
    }
