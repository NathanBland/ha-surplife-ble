"""Base entity shared by every Surplife BLE platform."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SurplifeCoordinator


class SurplifeEntity(CoordinatorEntity[SurplifeCoordinator]):
    """An entity of one light: named after its device, keyed by the light's address."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SurplifeCoordinator, key: str = "") -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.address}{key}"
        # The full device, so whichever platform registers first names it.
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.address)},
            connections={(CONNECTION_BLUETOOTH, coordinator.address)},
            manufacturer="MIHEAL / Surplife",
            name=coordinator.config_entry.title,
        )
