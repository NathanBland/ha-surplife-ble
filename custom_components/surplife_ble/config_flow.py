"""Config flow for Surplife BLE with discovery, validation, and manual fallback."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from bleak.exc import BleakError
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothServiceInfo, BluetoothServiceInfoBleak
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    CALIBRATION_OPTIONS,
    CONF_BLUE_GAIN,
    CONF_COLOR_SWAP,
    CONF_CONTROLLER_SIDE,
    CONF_DISCONNECT_DELAY,
    CONF_FLIP,
    CONF_GAMMA,
    CONF_GREEN_GAIN,
    CONF_IDLE_POLL_INTERVAL,
    CONF_RED_GAIN,
    DEFAULT_COLOR_SWAP,
    DEFAULT_DISCONNECT_DELAY,
    DEFAULT_IDLE_POLL_INTERVAL,
    DOMAIN,
    MAX_DISCONNECT_DELAY,
    MAX_IDLE_POLL_INTERVAL,
    MIN_DISCONNECT_DELAY,
    MIN_IDLE_POLL_INTERVAL,
)
from .core import calibration as color_calibration
from .core import curtain_c2
from .core.advert import SERVICE_DATA_PREFIX, parse_service_data
from .core.calibration import CalibrationError, ColorCalibration
from .core.products import product_for
from .core.protocol import COLOR_SWAPS
from .device import async_get_light_device

# Service data UUID prefix advertised by IOTBT/Surplife BLE lights.
# Devices may use 00005a00, 00005a02, etc. — match by prefix.
_SURPLIFE_SERVICE_DATA_PREFIX = SERVICE_DATA_PREFIX

# Timeout for connection validation during config flow
_VALIDATE_TIMEOUT = 10


def _matches_surplife(service_info: BluetoothServiceInfo) -> bool:
    """Check whether an advertised device looks like a Surplife BLE light."""
    local_name = (service_info.name or "").upper()
    if local_name.startswith("IOTBT"):
        return True
    return any(
        uuid.startswith(_SURPLIFE_SERVICE_DATA_PREFIX)
        for uuid in service_info.service_data
    )


async def _validate_device(hass: HomeAssistant, address: str) -> str | None:
    """Try to connect and verify the device responds.

    Returns an error key on failure, None on success.
    """
    from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

    ble_device = bluetooth.async_ble_device_from_address(hass, address, True)
    if ble_device is None:
        return "device_not_found"

    try:
        client = await establish_connection(
            BleakClientWithServiceCache,
            ble_device,
            address,
            lambda _c: None,
            use_services_cache=True,
            ble_device_callback=lambda: (
                bluetooth.async_ble_device_from_address(hass, address, True) or ble_device
            ),
            timeout=_VALIDATE_TIMEOUT,
        )
    except TimeoutError:
        return "cannot_connect"
    except BleakError:
        return "cannot_connect"
    else:
        await client.disconnect()
        return None


@callback
def _async_move_to_address(hass: HomeAssistant, entry: ConfigEntry, address: str) -> None:
    """Re-key a light's device and entities to a new address (a replaced lamp).

    Entity IDs, names, areas and history stay, because only the unique IDs change.
    """
    old = entry.data[CONF_ADDRESS]
    entities = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(entities, entry.entry_id):
        if entity.unique_id.startswith(old):
            entities.async_update_entity(
                entity.entity_id, new_unique_id=address + entity.unique_id[len(old) :]
            )
    devices = dr.async_get(hass)
    if device := async_get_light_device(hass, old, entry.entry_id):
        devices.async_update_device(
            device.id,
            new_identifiers={(DOMAIN, address)},
            new_connections={(dr.CONNECTION_BLUETOOTH, address)},
        )


class SurplifeBleConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle discovery and manual setup for Surplife BLE lights."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow for Surplife BLE."""
        return SurplifeBleOptionsFlow()

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered_devices: dict[str, BluetoothServiceInfoBleak] = {}

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle discovery via bluetooth advertisement matching."""
        await self.async_set_unique_id(discovery_info.address)
        entry = self.hass.config_entries.async_entry_for_domain_unique_id(
            DOMAIN, discovery_info.address
        )
        if entry is not None:
            # A light that is already set up: hand over the new route to it, or
            # retry a setup that was waiting for one.
            if entry.state is ConfigEntryState.LOADED:
                entry.runtime_data.coordinator.async_set_ble_device(
                    discovery_info.device, discovery_info.advertisement
                )
            elif entry.state is ConfigEntryState.SETUP_RETRY:
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
            return self.async_abort(reason="already_configured")
        self._discovery_info = discovery_info
        self._discovered_devices[discovery_info.address] = discovery_info
        name = discovery_info.name or discovery_info.address
        info = parse_service_data(discovery_info.service_data, discovery_info.address)
        product = product_for(info.product_id) if info is not None else None
        if product is not None:
            name = f"{name}: {product.label}"
        self.context["title_placeholders"] = {"name": name}
        return await self.async_step_user()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show discovered devices or accept manual address entry."""
        errors: dict[str, str] = {}

        if user_input is not None:
            if user_input[CONF_ADDRESS] == "__manual":
                return await self.async_step_manual()
            address = user_input[CONF_ADDRESS].strip().upper()
            name = user_input.get(CONF_NAME, "").strip() or "Surplife BLE light"

            await self.async_set_unique_id(address)
            self._abort_if_unique_id_configured()

            # Discovered or typed, connect once before creating the entry.
            error = await _validate_device(self.hass, address)
            if error:
                errors[CONF_ADDRESS] = error
            else:
                return self.async_create_entry(
                    title=name,
                    data={CONF_ADDRESS: address},
                )

        # Gather discovered devices that match our criteria
        if self._discovery_info is not None:
            self._discovered_devices[self._discovery_info.address] = self._discovery_info

        for service_info in bluetooth.async_discovered_service_info(self.hass):
            if service_info.address in self._discovered_devices:
                continue
            if _matches_surplife(service_info):
                self._discovered_devices[service_info.address] = service_info

        # Build dropdown of discovered devices + manual entry option
        discovered_options = {
            addr: info.name or addr
            for addr, info in self._discovered_devices.items()
        }

        if discovered_options:
            schema = vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): vol.In(
                        {"__manual": "Enter address manually", **discovered_options}
                    ),
                    vol.Optional(CONF_NAME, default=""): str,
                }
            )
        else:
            schema = vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): str,
                    vol.Optional(CONF_NAME, default="Surplife BLE light"): str,
                }
            )

        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "discovered_count": str(len(discovered_options)),
            },
        )

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual address entry."""
        errors: dict[str, str] = {}

        if user_input is not None:
            address = user_input[CONF_ADDRESS].strip().upper()
            name = user_input.get(CONF_NAME, "").strip() or "Surplife BLE light"
            await self.async_set_unique_id(address)
            self._abort_if_unique_id_configured()

            error = await _validate_device(self.hass, address)
            if error:
                errors[CONF_ADDRESS] = error
            else:
                return self.async_create_entry(
                    title=name,
                    data={CONF_ADDRESS: address},
                )

        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): str,
                    vol.Optional(CONF_NAME, default="Surplife BLE light"): str,
                }
            ),
            errors=errors,
            description_placeholders={},
        )


    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the name, or the address of a lamp that was replaced."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            address = user_input[CONF_ADDRESS].strip().upper()
            name = user_input.get(CONF_NAME, "").strip() or entry.title
            if address != entry.unique_id:
                # The address is the light's identity: a new one must not belong
                # to another entry.
                await self.async_set_unique_id(address)
                self._abort_if_unique_id_configured()
            error = await _validate_device(self.hass, address)
            if error:
                errors[CONF_ADDRESS] = error
            else:
                # Entries made before addresses were upper-cased keep a lower-case
                # one; re-key them too, or the reload would make new entities.
                if address != entry.data[CONF_ADDRESS]:
                    _async_move_to_address(self.hass, entry, address)
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=address,
                    title=name,
                    data_updates={CONF_ADDRESS: address},
                )
        current = user_input or {CONF_ADDRESS: entry.data[CONF_ADDRESS], CONF_NAME: entry.title}
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS, default=current[CONF_ADDRESS]): str,
                    vol.Optional(CONF_NAME, default=current.get(CONF_NAME, "")): str,
                }
            ),
            errors=errors,
        )


def _gain_selector() -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=color_calibration.GAIN_MIN,
            max=color_calibration.GAIN_MAX,
            step=0.05,
            mode=NumberSelectorMode.SLIDER,
        )
    )


def _gamma_selector() -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=color_calibration.GAMMA_MIN,
            max=color_calibration.GAMMA_MAX,
            step=0.05,
            mode=NumberSelectorMode.SLIDER,
        )
    )


def _color_swap_selector() -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=list(COLOR_SWAPS),
            mode=SelectSelectorMode.DROPDOWN,
            translation_key=CONF_COLOR_SWAP,
        )
    )


def _controller_side_selector() -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=list(curtain_c2.CONTROLLER_SIDES),
            mode=SelectSelectorMode.DROPDOWN,
            translation_key=CONF_CONTROLLER_SIDE,
        )
    )


class SurplifeBleOptionsFlow(OptionsFlow):
    """Connection options for every light, plus orientation and color for curtains.

    The curtain's controller side and upside-down flag are the defaults for every image
    upload. Its color calibration is a gain per channel and a gamma.
    """

    def _is_curtain(self) -> bool:
        runtime_data = getattr(self.config_entry, "runtime_data", None)
        client = getattr(getattr(runtime_data, "coordinator", None), "client", None)
        return bool(getattr(client, "is_curtain", False))

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage Surplife BLE options."""
        options = dict(self.config_entry.options)
        curtain = self._is_curtain()
        errors: dict[str, str] = {}
        if user_input is not None:
            if curtain:
                try:
                    ColorCalibration.from_dict(
                        {key: user_input[key] for key in CALIBRATION_OPTIONS if key in user_input}
                    )
                except CalibrationError:
                    errors["base"] = "invalid_calibration"
                side = user_input.get(CONF_CONTROLLER_SIDE, "left")
                if side not in curtain_c2.CONTROLLER_SIDES:
                    errors["base"] = "invalid_orientation"
            if not errors:
                # Keep options this form did not show (curtain options while the
                # device is not resolved yet).
                return self.async_create_entry(title="", data={**options, **user_input})

        if user_input is not None:
            # Show the form again with what was typed.
            options = {**options, **user_input}
        current_delay = options.get(CONF_DISCONNECT_DELAY, DEFAULT_DISCONNECT_DELAY)
        current_poll = options.get(CONF_IDLE_POLL_INTERVAL, DEFAULT_IDLE_POLL_INTERVAL)
        schema: dict[Any, Any] = {
            vol.Required(
                CONF_DISCONNECT_DELAY,
                default=current_delay,
            ): vol.All(
                vol.Coerce(int),
                vol.Range(min=MIN_DISCONNECT_DELAY, max=MAX_DISCONNECT_DELAY),
            ),
            vol.Required(
                CONF_IDLE_POLL_INTERVAL,
                default=current_poll,
            ): vol.All(
                vol.Coerce(int),
                vol.Range(min=MIN_IDLE_POLL_INTERVAL, max=MAX_IDLE_POLL_INTERVAL),
            ),
        }
        if not curtain:
            # Curtains build their color a different way (see core/curtain_c2.py) and
            # have their own per-channel calibration below. Every other light takes
            # the swap, whatever codec it speaks.
            schema[
                vol.Required(
                    CONF_COLOR_SWAP,
                    default=options.get(CONF_COLOR_SWAP, DEFAULT_COLOR_SWAP),
                )
            ] = _color_swap_selector()
        if curtain:
            try:
                current = ColorCalibration.from_dict(
                    {k: v for k, v in options.items() if k in CALIBRATION_OPTIONS}
                )
            except CalibrationError:
                current = ColorCalibration()
            defaults = {
                CONF_CONTROLLER_SIDE: options.get(CONF_CONTROLLER_SIDE, "left"),
                CONF_FLIP: options.get(CONF_FLIP, False),
                **current.to_dict(),
                # After an error the form keeps what was typed, even out of range.
                **{k: v for k, v in (user_input or {}).items() if k in CALIBRATION_OPTIONS},
            }
            schema.update(
                {
                    vol.Required(
                        CONF_CONTROLLER_SIDE, default=defaults[CONF_CONTROLLER_SIDE]
                    ): _controller_side_selector(),
                    vol.Required(CONF_FLIP, default=defaults[CONF_FLIP]): BooleanSelector(),
                    vol.Required(CONF_RED_GAIN, default=defaults[CONF_RED_GAIN]): _gain_selector(),
                    vol.Required(
                        CONF_GREEN_GAIN, default=defaults[CONF_GREEN_GAIN]
                    ): _gain_selector(),
                    vol.Required(
                        CONF_BLUE_GAIN, default=defaults[CONF_BLUE_GAIN]
                    ): _gain_selector(),
                    vol.Required(CONF_GAMMA, default=defaults[CONF_GAMMA]): _gamma_selector(),
                }
            )
        return self.async_show_form(
            step_id="init", data_schema=vol.Schema(schema), errors=errors
        )
