"""Set up the Surplife BLE integration."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import SurplifeConfigEntry


async def async_setup_entry(hass: HomeAssistant, entry: SurplifeConfigEntry) -> bool:
    """Set up a Surplife BLE device from a config entry."""
    from homeassistant.components import bluetooth
    from homeassistant.const import CONF_ADDRESS
    from homeassistant.core import callback

    from .const import (
        CONF_DISCONNECT_DELAY,
        CONF_IDLE_POLL_INTERVAL,
        DEFAULT_DISCONNECT_DELAY,
        DEFAULT_IDLE_POLL_INTERVAL,
        PLATFORMS,
    )
    from .coordinator import SurplifeCoordinator, SurplifeRuntimeData
    from .library import EffectLibrary

    address = entry.data[CONF_ADDRESS]
    coordinator = SurplifeCoordinator(hass, entry)
    coordinator.library = EffectLibrary(hass, entry.entry_id)
    await coordinator.library.async_load()
    entry.runtime_data = SurplifeRuntimeData(coordinator=coordinator)

    @callback
    def _async_update_ble(
        service_info: bluetooth.BluetoothServiceInfoBleak,
        _change: bluetooth.BluetoothChange,
    ) -> None:
        coordinator.async_set_ble_device(service_info.device, service_info.advertisement)

    entry.async_on_unload(
        bluetooth.async_register_callback(
            hass,
            _async_update_ble,
            {"address": address},
            bluetooth.BluetoothScanningMode.PASSIVE,
        )
    )

    @callback
    def _async_unavailable(_service_info: bluetooth.BluetoothServiceInfoBleak) -> None:
        coordinator.async_mark_unavailable()

    entry.async_on_unload(
        bluetooth.async_track_unavailable(hass, _async_unavailable, address, connectable=True)
    )

    async def _async_update_options(
        _hass: HomeAssistant, updated_entry: SurplifeConfigEntry
    ) -> None:
        options = updated_entry.options
        await updated_entry.runtime_data.coordinator.async_apply_options(
            options.get(CONF_DISCONNECT_DELAY, DEFAULT_DISCONNECT_DELAY),
            options.get(CONF_IDLE_POLL_INTERVAL, DEFAULT_IDLE_POLL_INTERVAL),
        )
        # Curtain color calibration and orientation.
        updated_entry.runtime_data.coordinator.async_update_options()

    entry.async_on_unload(entry.add_update_listener(_async_update_options))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(
        hass,
        coordinator.async_refresh(),
        "Surplife BLE initial refresh",
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SurplifeConfigEntry) -> bool:
    """Unload the entity and close any BLE connection."""
    from .const import PLATFORMS

    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.coordinator.async_disconnect()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: SurplifeConfigEntry) -> None:
    """Delete the saved effects and pictures of a removed light."""
    from .library import async_remove_library

    await async_remove_library(hass, entry.entry_id)
