"""Set up the Surplife BLE integration."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.device_registry import DeviceEntry
    from homeassistant.helpers.typing import ConfigType

    from .coordinator import SurplifeConfigEntry


def _config_schema() -> Any:
    """Lights are set up from the UI only.

    Home Assistant is imported lazily throughout this module, because the bundled
    library in core/ (and its CLI) imports this package without Home Assistant.
    """
    try:
        from homeassistant.helpers import config_validation as cv
    except ImportError:
        return None
    return cv.config_entry_only_config_schema(DOMAIN)


CONFIG_SCHEMA = _config_schema()


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's actions."""
    from .light import async_setup_services

    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SurplifeConfigEntry) -> bool:
    """Set up a Surplife BLE device from a config entry."""
    from homeassistant.components import bluetooth
    from homeassistant.const import CONF_ADDRESS
    from homeassistant.core import callback
    from homeassistant.exceptions import ConfigEntryNotReady

    from .const import (
        CONF_DISCONNECT_DELAY,
        CONF_IDLE_POLL_INTERVAL,
        DEFAULT_DISCONNECT_DELAY,
        DEFAULT_IDLE_POLL_INTERVAL,
        PLATFORMS,
    )
    from .coordinator import SurplifeCoordinator, SurplifeRuntimeData
    from .issues import NO_CONNECTABLE_ROUTE, NO_CONNECTABLE_SCANNER, async_set_route_issue
    from .library import EffectLibrary

    address = entry.data[CONF_ADDRESS]
    if bluetooth.async_ble_device_from_address(hass, address.upper(), True) is None:
        if not bluetooth.async_scanner_count(hass, connectable=True):
            async_set_route_issue(hass, entry, NO_CONNECTABLE_SCANNER)
        elif bluetooth.async_ble_device_from_address(hass, address.upper(), False) is not None:
            async_set_route_issue(hass, entry, NO_CONNECTABLE_ROUTE)
        else:
            async_set_route_issue(hass, entry, None)
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="not_reachable",
            translation_placeholders={"address": address},
        )
    async_set_route_issue(hass, entry, None)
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


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: SurplifeConfigEntry, device: DeviceEntry
) -> bool:
    """Let a device be deleted unless it is the light this entry controls now.

    Devices left behind by an earlier address (before a reconfigure) can go.
    """
    from homeassistant.const import CONF_ADDRESS

    address = entry.data[CONF_ADDRESS].upper()
    return not any(
        domain == DOMAIN and identifier.upper() == address
        for domain, identifier in device.identifiers
    )


async def async_remove_entry(hass: HomeAssistant, entry: SurplifeConfigEntry) -> None:
    """Delete the saved effects, pictures and repair issues of a removed light."""
    from .issues import async_delete_issues
    from .library import async_remove_library

    async_delete_issues(hass, entry)

    await async_remove_library(hass, entry.entry_id)
