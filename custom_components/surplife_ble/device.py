"""Find a light's device in the device registry."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN


def async_get_light_device(
    hass: HomeAssistant, address: str, entry_id: str
) -> dr.DeviceEntry | None:
    """Return the device a config entry made for the light at ``address``.

    Home Assistant 2026.12 replaced ``async_get_device`` with
    ``async_get_device_by_identifier``; the old call stops working in 2027.8.
    Use the new one when it's there, so older releases keep working.
    """
    registry = dr.async_get(hass)
    identifier = (DOMAIN, address)
    by_identifier = getattr(registry, "async_get_device_by_identifier", None)
    if by_identifier is not None:
        device: dr.DeviceEntry | None = by_identifier(identifier, entry_id)
        return device
    return registry.async_get_device(identifiers={identifier})
