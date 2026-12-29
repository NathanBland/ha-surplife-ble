"""Bluetooth connection and state coordination for Surplife BLE."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any, cast

from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from bleak.exc import BleakError
from bleak_retry_connector import (
    BleakClientWithServiceCache,
    BleakOutOfConnectionSlotsError,
    establish_connection,
)
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CALIBRATION_OPTIONS,
    CONF_COLOR_SWAP,
    CONF_CONTROLLER_SIDE,
    CONF_DEVICE_TYPE,
    CONF_DISCONNECT_DELAY,
    CONF_FLIP,
    CONF_IDLE_POLL_INTERVAL,
    CONF_MATRIX_HEIGHT,
    CONF_MATRIX_PRODUCT_ID,
    CONF_MATRIX_REAPPLY_MEDIA,
    CONF_MATRIX_SCALE_MODE,
    CONF_MATRIX_WIDTH,
    DEFAULT_COLOR_SWAP,
    DEFAULT_DISCONNECT_DELAY,
    DEFAULT_IDLE_POLL_INTERVAL,
    DEFAULT_MATRIX_SCALE_MODE,
    DEVICE_TYPE_MATRIX,
    EVENT_EXTERNAL_CHANGE,
    EXTERNAL_CHANGED,
    EXTERNAL_TURNED_OFF,
    EXTERNAL_TURNED_ON,
    MATRIX_SCALE_MODES,
    UPDATE_INTERVAL,
)
from .core import curtain_c2
from .core.advert import AdvertInfo, parse_service_data
from .core.animations import (
    DEFAULT_COLORS,
    DEFAULT_SPEED,
    DIRECTIONS,
    AnimationCommand,
    animation_for_model,
    animation_named,
)
from .core.calibration import IDENTITY, CalibrationError, ColorCalibration
from .core.client import ControlLocked, LightClient
from .core.library import FrameOptions, upload_digest
from .core.matrix_client import MatrixClient
from .core.matrix_gif import ScaleMode, encode_image
from .core.models import LightState, apply_assumed_rgb, rgb_state_matches
from .core.moods import mood_named
from .core.pixels import PixelCommand
from .core.presets import preset_colors
from .core.products import curtain_grid_size as product_curtain_grid_size
from .core.products import product_for
from .core.protocol import COLOR_SWAPS, IOTBT_PIXEL_POINTS
from .errors import locked
from .issues import (
    MATRIX_RECONNECT_STOPPED,
    OUT_OF_CONNECTION_SLOTS,
    UNSUPPORTED_PRODUCT,
    async_set_issue,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .library import EffectLibrary

_LOGGER = logging.getLogger(__name__)
_ASSUMED_RGB_SECONDS = 5.0
_CONFIRMATION_DELAY_SECONDS = 0.3
# Segment changes arriving this close together (a scene) share one write.
_SEGMENT_COALESCE_SECONDS = 0.1
# Upper bound for the GATT work of one poll or command once connected. The
# connection itself is bounded by bleak_retry_connector, which needs longer on
# Bluetooth proxies, so it is not included.
_OPERATION_TIMEOUT_SECONDS = 15.0
# Identifying an unresolved device writes up to 12 probe frames to FF01 and
# waits 1.25 s after each (twice when a reply needs confirming), so it needs
# a larger budget than a resolved query.
_PROBE_TIMEOUT_SECONDS = 60.0
# Curtain and Matrix uploads have bounded per-step waits; this is the outer guard.
_UPLOAD_TIMEOUT_SECONDS = 600.0
_DISCONNECT_TIMEOUT_SECONDS = 10.0
# Upper bound for one connection attempt. bleak_retry_connector retries a
# canceled connection (ESP_GATT_CONN_CONN_CANCEL) up to nine times with a
# backoff, which takes minutes for a lamp at the edge of range. A connection
# that works, even through a proxy, completes well within this.
_CONNECT_ATTEMPT_TIMEOUT_SECONDS = 15.0
# Connection attempts a command makes before giving up. The Bluetooth route is
# refreshed before each one. Polls make one attempt each, so they retry every
# poll interval on their own.
_COMMAND_CONNECT_ATTEMPTS = 2
# After a command runs out of connection attempts, commands fail at once for
# this long instead of each making its own attempts behind the device lock.
# Polls keep trying, and a failed poll does not start the cooldown: an idle poll
# that misses one route should not make the user's next command fail.
_CONNECT_COOLDOWN_SECONDS = 30.0
# A link can stay "connected" while the lamp stops answering. Drop it after this
# many failed polls in a row, so the next poll makes a fresh connection.
_RECONNECT_AFTER_FAILURES = 2
# Keep showing the last known state (marked assumed) for this many failed polls
# in a row before the entity becomes unavailable.
_TOLERATED_FAILURES = 3
# Wait between attempts to identify an unresolved device, doubling up to the cap.
_PROBE_BACKOFF_BASE_SECONDS = 15.0
_PROBE_BACKOFF_MAX_SECONDS = 300.0
# State frames that arrive this soon after a poll or command are late replies to
# it, not something the lamp sent on its own, so they are not treated as pushes.
_PUSH_QUIET_SECONDS = 1.0
_MATRIX_RECONNECT_BASE_SECONDS = 15.0
_MATRIX_RECONNECT_MAX_SECONDS = 300.0
_MATRIX_RECONNECT_MAX_FAILURES = 3
_MATRIX_RECONNECT_IDLE_SECONDS = 60.0
_MATRIX_RECONNECT_COOLDOWN_SECONDS = 900.0
_MATRIX_COMMAND_TIMEOUT_SECONDS = 20.0


def matrix_backoff_delay(failure: int) -> float:
    """Bounded exponential backoff; one connection attempt per delay."""
    exponent = max(0, failure - 1)
    return float(
        min(
            _MATRIX_RECONNECT_BASE_SECONDS * 2**exponent,
            _MATRIX_RECONNECT_MAX_SECONDS,
        )
    )


def _failure_reason(err: BaseException) -> str:
    """Describe a failed poll; a timeout's own message is empty."""
    if isinstance(err, TimeoutError) and not str(err):
        return "the light did not answer in time"
    return str(err) or type(err).__name__


class ConnectionFailed(UpdateFailed):
    """Connecting to the device failed or took too long."""


@dataclass(slots=True)
class SurplifeRuntimeData:
    """Runtime data stored on the config entry."""

    coordinator: SurplifeCoordinator


type SurplifeConfigEntry = ConfigEntry[SurplifeRuntimeData]


class SurplifeCoordinator(DataUpdateCoordinator[LightState]):
    """Manage the resolved client and expose normalized state."""

    config_entry: SurplifeConfigEntry

    def __init__(self, hass: HomeAssistant, entry: SurplifeConfigEntry) -> None:
        options = entry.options
        self._disconnect_delay: int = max(
            0, int(options.get(CONF_DISCONNECT_DELAY, DEFAULT_DISCONNECT_DELAY))
        )
        self._idle_poll_minutes: int = max(
            0, int(options.get(CONF_IDLE_POLL_INTERVAL, DEFAULT_IDLE_POLL_INTERVAL))
        )
        self._entry_matrix = entry.data.get(CONF_DEVICE_TYPE) == DEVICE_TYPE_MATRIX
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=None if self._entry_matrix else self._poll_interval(),
            # BLE devices can't handle concurrent commands — serialize per device
            always_update=False,
        )
        self.address: str = entry.data[CONF_ADDRESS]
        self.client: LightClient | MatrixClient | None = None
        self._matrix_reconnect_task: Any = None
        self._matrix_reconnect_active = False
        self._matrix_failures = 0
        self._matrix_reapply_failures = 0
        self._matrix_reconnect_stopped = False
        self._matrix_closing = False
        self._matrix_sleep = asyncio.sleep
        self._matrix_clock_style: int | None = None
        self._matrix_media_title: str | None = None
        self._matrix_media_active = False
        self._matrix_last_gif: bytes | None = None
        self._matrix_speed = 50
        self._ble_device: BLEDevice | None = None
        self._advertisement: AdvertisementData | None = None
        self._was_available: bool = False
        self._ble_visible: bool = False
        self._operation_lock = asyncio.Lock()
        self._push_quiet_until = 0.0
        # Product and firmware from the advertisement, before any connection.
        self.advert_info: AdvertInfo | None = None
        self._assumed_rgb: tuple[int, int, int] | None = None
        self._assumed_rgb_brightness: int | None = None
        self._assumed_rgb_deadline: float | None = None
        self._confirmation_generation = 0
        self._consecutive_failures = 0
        self._probe_failures = 0
        self._strip_profile_attempted = False
        self._next_probe_at: float | None = None
        self._connect_failed_at: float | None = None
        # None until the first connection says whether a slots issue is open.
        self._slots_issue: bool | None = None
        self._external_listeners: list[Callable[[str], None]] = []
        self._disconnect_timer: asyncio.TimerHandle | None = None
        self._disconnect_task: asyncio.Task[None] | None = None
        self._segment_target: list[tuple[int, int, int]] | None = None
        self._segment_generation = 0
        self._segment_sent_generation = 0
        self._segment_lock = asyncio.Lock()
        self._calibration = self._load_calibration()
        self._controller_side, self._flip = self._load_orientation()
        # IOTBT curtain only: kept in memory for the Screen entities.
        self.animation_title: str | None = None
        self.preview_png: bytes | None = None
        self.preview_updated: datetime | None = None
        self._last_animation_speed: int = 50
        # Saved effects; set up by async_setup_entry.
        self.library: EffectLibrary | None = None
        # The last picture Home Assistant uploaded (bytes, name, FrameOptions), so
        # save_effect can keep it.
        self.last_upload: tuple[bytes, str, FrameOptions] | None = None

    @property
    def disconnect_delay(self) -> int:
        """Seconds of inactivity before disconnecting (0 keeps a persistent link)."""
        return self._disconnect_delay

    @property
    def idle_poll_minutes(self) -> int:
        """Minutes between state reads in on-demand mode (0 turns them off)."""
        return self._idle_poll_minutes

    def _poll_interval(self) -> timedelta | None:
        if self.is_matrix:
            return None
        if self.keep_connected:
            return UPDATE_INTERVAL
        if self._idle_poll_minutes > 0:
            return timedelta(minutes=self._idle_poll_minutes)
        return None

    @property
    def keep_connected(self) -> bool:
        """Return True when configured for a persistent link."""
        return self.is_matrix or self._disconnect_delay == 0

    @property
    def on_demand(self) -> bool:
        """Return True when idle connections are closed after disconnect_delay."""
        return not self.is_matrix and self._disconnect_delay > 0

    @property
    def is_matrix(self) -> bool:
        return self._entry_matrix

    def is_ble_visible(self) -> bool:
        """Return True when Home Assistant has a connectable route to the device."""
        return (
            bluetooth.async_ble_device_from_address(self.hass, self.address.upper(), True)
            is not None
        )

    @property
    def device_available(self) -> bool:
        """Whether the light entities should show as available.

        A persistent link follows the polls. On demand, the lamp is usable
        whenever Home Assistant has a connectable route to it, unless polls made
        while it was visible keep failing.
        """
        if self.is_matrix:
            return bool(
                self._matrix_reconnect_stopped
                or (
                    self.last_update_success
                    and isinstance(self.client, MatrixClient)
                    and self.client.connected
                    and self.client.resolved
                )
            )
        if self.keep_connected:
            return self.last_update_success
        if not self.is_ble_visible():
            return False
        return self.last_update_success or self.data is None

    def _cancel_disconnect_timer(self) -> None:
        if self._disconnect_timer is not None:
            self._disconnect_timer.cancel()
            self._disconnect_timer = None

    def _schedule_disconnect(self) -> None:
        self._cancel_disconnect_timer()
        if self.keep_connected:
            return
        with suppress(RuntimeError):
            loop = asyncio.get_running_loop()
            self._disconnect_timer = loop.call_later(
                self._disconnect_delay, self._trigger_idle_disconnect
            )

    def _trigger_idle_disconnect(self) -> None:
        self._disconnect_timer = None
        with suppress(RuntimeError):
            loop = asyncio.get_running_loop()
            task = loop.create_task(self._async_idle_disconnect())
            self._disconnect_task = task
            task.add_done_callback(self._clear_disconnect_task)

    def _clear_disconnect_task(self, task: asyncio.Task[None]) -> None:
        if self._disconnect_task is task:
            self._disconnect_task = None

    async def _async_idle_disconnect(self) -> None:
        async with self._operation_lock:
            if self.keep_connected or self._disconnect_timer is not None:
                return
            if self.client is None or not self.client.connected:
                return
            _LOGGER.debug(
                "Disconnecting idle Surplife BLE device %s after %ss",
                self.address,
                self._disconnect_delay,
            )
            await self._async_reset_connection()

    async def async_apply_options(self, delay: int, idle_poll_minutes: int) -> None:
        """Apply updated connection options from the config entry."""
        if self.is_matrix:
            return
        self._disconnect_delay = max(0, int(delay))
        self._idle_poll_minutes = max(0, int(idle_poll_minutes))
        self.update_interval = self._poll_interval()
        # Home Assistant only reads the interval when it schedules the next
        # refresh, so replace the one already scheduled with the old interval.
        self._async_unsub_refresh()
        if self.update_interval is not None and self._listeners:
            self._schedule_refresh()
        if self.keep_connected:
            self._cancel_disconnect_timer()
            await self.async_request_refresh()
        elif self.client is not None and self.client.connected:
            self._schedule_disconnect()

    @property
    def calibration(self) -> ColorCalibration:
        """The curtain color calibration from the entry options (identity if unset)."""
        return self._calibration

    def _load_calibration(self) -> ColorCalibration:
        options = {
            key: value
            for key, value in dict(self.config_entry.options).items()
            if key in CALIBRATION_OPTIONS
        }
        try:
            return ColorCalibration.from_dict(options)
        except CalibrationError as err:
            _LOGGER.warning("Ignoring invalid color calibration options: %s", err)
            return IDENTITY

    @property
    def controller_side(self) -> str:
        """Which side of the picture the controller box hangs on: ``left`` or ``right``."""
        return self._controller_side

    @property
    def flip(self) -> bool:
        """True when the curtain hangs upside down (swap top and bottom)."""
        return self._flip

    def _load_orientation(self) -> tuple[str, bool]:
        options = self.config_entry.options
        side = options.get(CONF_CONTROLLER_SIDE, "left")
        if side not in curtain_c2.CONTROLLER_SIDES:
            _LOGGER.warning("Ignoring invalid controller side option %r", side)
            side = "left"
        return side, bool(options.get(CONF_FLIP, False))

    def async_update_options(self) -> None:
        """Apply changed options (calibration, orientation, color swap) without reconnecting."""
        self._calibration = self._load_calibration()
        self._controller_side, self._flip = self._load_orientation()
        self._apply_color_swap()
        if isinstance(self.client, LightClient):
            self.client.curtain_calibration = self._calibration

    @property
    def color_swap(self) -> str:
        """The strip's channel swap, from this light's own options."""
        swap = self.config_entry.options.get(CONF_COLOR_SWAP, DEFAULT_COLOR_SWAP)
        return swap if swap in COLOR_SWAPS else DEFAULT_COLOR_SWAP

    def _apply_color_swap(self) -> None:
        """Hand this light's channel swap to its client."""
        if isinstance(self.client, LightClient):
            self.client.color_swap = self.color_swap

    def async_set_ble_device(
        self, device: BLEDevice, advertisement: AdvertisementData | None
    ) -> None:
        """Refresh the nearest-adapter BLEDevice from Home Assistant's cache."""
        self._ble_device = device
        self._advertisement = advertisement
        if (
            advertisement is not None
            and (info := parse_service_data(advertisement.service_data, self.address))
            and info != self.advert_info
        ):
            self.advert_info = info
            async_set_issue(
                self.hass,
                self.config_entry,
                UNSUPPORTED_PRODUCT,
                not self._entry_matrix and product_for(info.product_id) is None,
                product_id=f"0x{info.product_id:04X}",
                version=info.version_label,
            )
        if self.client:
            self.client.set_ble_device(device, advertisement)
        if not self._ble_visible:
            self._ble_visible = True
            if self.on_demand:
                self.async_update_listeners()

    def async_mark_unavailable(self) -> None:
        """Home Assistant stopped seeing the device; update the entities."""
        self._ble_visible = False
        _LOGGER.debug("Surplife BLE device %s is no longer seen", self.address)
        if self.on_demand:
            self.async_update_listeners()

    def _current_ble_device(self, fallback: BLEDevice | None = None) -> BLEDevice | None:
        return (
            bluetooth.async_ble_device_from_address(
                self.hass,
                self.address.upper(),
                True,
            )
            or self._ble_device
            or fallback
        )

    async def _async_client_factory(self, device: BLEDevice) -> BleakClientWithServiceCache:
        """Use Home Assistant's retrying connection helper and service cache."""
        options: dict[str, Any] = {"use_services_cache": True}
        if self._entry_matrix:
            options["max_attempts"] = 1
        return await establish_connection(
            BleakClientWithServiceCache,
            device,
            self.config_entry.title,
            lambda disconnected: (
                self.client.mark_disconnected(disconnected) if self.client else None
            ),
            ble_device_callback=lambda: self._current_ble_device(device) or device,
            **options,
        )

    async def _async_get_client(
        self, *, attempts: int = 1, start_cooldown: bool = False
    ) -> LightClient | MatrixClient:
        loop = asyncio.get_running_loop()
        for attempt in range(1, attempts + 1):
            client = self._prepare_client()
            if client.connected:
                return client
            try:
                async with asyncio.timeout(_CONNECT_ATTEMPT_TIMEOUT_SECONDS):
                    await client.connect()
            except Exception as err:
                if isinstance(err, TimeoutError):
                    message = f"timed out after {_CONNECT_ATTEMPT_TIMEOUT_SECONDS:.0f} s"
                else:
                    message = str(err) or type(err).__name__
                if attempt < attempts:
                    _LOGGER.debug(
                        "Connection attempt %s/%s to %s failed, retrying: %s",
                        attempt,
                        attempts,
                        self.address,
                        message,
                    )
                    continue
                if start_cooldown:
                    self._connect_failed_at = loop.time()
                if isinstance(err, BleakOutOfConnectionSlotsError):
                    self._set_slots_issue(True)
                raise ConnectionFailed(
                    f"Could not connect to Bluetooth device {self.address} "
                    f"after {attempts} attempt(s): {message}"
                ) from err
            self._connect_failed_at = None
            self._set_slots_issue(False)
            return client
        raise AssertionError("unreachable")

    def _set_slots_issue(self, active: bool) -> None:
        if active != self._slots_issue:
            self._slots_issue = active
            async_set_issue(self.hass, self.config_entry, OUT_OF_CONNECTION_SLOTS, active)

    def _prepare_client(self) -> LightClient | MatrixClient:
        """Point the client at Home Assistant's current best route to the device."""
        if current_device := self._current_ble_device():
            self._ble_device = current_device
        if self._ble_device is None:
            raise UpdateFailed(f"Bluetooth device {self.address} is not currently reachable")
        if self._entry_matrix:
            if self.client is None or not isinstance(self.client, MatrixClient):
                self.client = MatrixClient(
                    self._ble_device,
                    self._advertisement,
                    width=int(self.config_entry.data.get(CONF_MATRIX_WIDTH, 1)),
                    height=int(self.config_entry.data.get(CONF_MATRIX_HEIGHT, 1)),
                    product_id=self.config_entry.data.get(CONF_MATRIX_PRODUCT_ID),
                    client_factory=self._async_client_factory,
                    sleep=self._async_matrix_delay,
                    connected_listener=self._async_matrix_connected,
                    disconnected_listener=self._async_matrix_disconnected,
                )
            else:
                self.client.set_ble_device(self._ble_device, self._advertisement)
            return self.client
        if self.client is None:
            self.client = LightClient(
                self._ble_device,
                self._advertisement,
                client_factory=self._async_client_factory,
            )
        else:
            self.client.set_ble_device(self._ble_device, self._advertisement)
        light_client = cast(LightClient, self.client)
        light_client.packet_listener = self._async_handle_packet
        light_client.curtain_calibration = self.calibration
        light_client.color_swap = self.color_swap
        return self.client

    def _connect_cooldown_active(self) -> bool:
        if self._connect_failed_at is None or (self.client and self.client.connected):
            return False
        elapsed = asyncio.get_running_loop().time() - self._connect_failed_at
        return elapsed < _CONNECT_COOLDOWN_SECONDS

    def _clear_assumed_rgb(self) -> None:
        self._assumed_rgb = None
        self._assumed_rgb_brightness = None
        self._assumed_rgb_deadline = None

    def _reconcile_assumed_rgb(self, state: LightState) -> LightState:
        if self._assumed_rgb is None or self._assumed_rgb_brightness is None:
            state.assumed = False
            return state
        if rgb_state_matches(state, self._assumed_rgb, self._assumed_rgb_brightness):
            self._clear_assumed_rgb()
            state.assumed = False
            return state
        deadline = self._assumed_rgb_deadline
        if deadline is None or asyncio.get_running_loop().time() >= deadline:
            self._clear_assumed_rgb()
            state.assumed = False
            return state
        return apply_assumed_rgb(
            state,
            self._assumed_rgb,
            self._assumed_rgb_brightness,
        )

    @property
    def is_curtain(self) -> bool:
        """True once resolved as a curtain, or remembered from storage after a restart."""
        client = self.client
        if isinstance(client, MatrixClient):
            return False
        if client is not None and client.resolved:
            return client.is_curtain
        return bool(
            (client is not None and client.is_curtain)
            or (self.library is not None and self.library.is_curtain)
        )

    @property
    def curtain_grid_size(self) -> tuple[int, int]:
        """Pixel matrix dimensions for this curtain (from client or stored product_id)."""
        if isinstance(self.client, LightClient) and self.client.resolved:
            return self.client.curtain_grid_size
        product_id = self.library.product_id if self.library is not None else None
        return product_curtain_grid_size(product_id)

    @property
    def matrix_grid_size(self) -> tuple[int, int]:
        if isinstance(self.client, MatrixClient):
            return self.client.grid_size
        return (
            int(self.config_entry.data.get(CONF_MATRIX_WIDTH, 1)),
            int(self.config_entry.data.get(CONF_MATRIX_HEIGHT, 1)),
        )

    @property
    def matrix_scale_mode(self) -> str:
        mode = self.config_entry.options.get(CONF_MATRIX_SCALE_MODE, DEFAULT_MATRIX_SCALE_MODE)
        return str(mode)

    @property
    def matrix_reapply_media(self) -> bool:
        return bool(self.config_entry.options.get(CONF_MATRIX_REAPPLY_MEDIA, False))

    @property
    def matrix_speed(self) -> int:
        if self.data is not None and self.data.speed is not None:
            return max(1, min(100, self.data.speed))
        return self._matrix_speed

    @property
    def matrix_clock_style(self) -> int | None:
        return self._matrix_clock_style

    @property
    def matrix_media_title(self) -> str | None:
        return self._matrix_media_title

    @property
    def matrix_media_active(self) -> bool:
        return self._matrix_media_active

    @property
    def matrix_has_cached_media(self) -> bool:
        return self._matrix_last_gif is not None

    def _async_matrix_connected(self) -> None:
        self._matrix_failures = 0
        self._matrix_reconnect_stopped = False
        async_set_issue(self.hass, self.config_entry, MATRIX_RECONNECT_STOPPED, False)
        self._async_mark_available()

    def _async_mark_available(self) -> None:
        if not self._ble_visible:
            self._ble_visible = True
        self.async_update_listeners()

    def _async_matrix_disconnected(self) -> None:
        if self._matrix_closing:
            return
        self.last_update_success = False
        self.async_update_listeners()
        self._schedule_matrix_reconnect()

    def _schedule_matrix_reconnect(self) -> None:
        if (
            self._matrix_closing
            or not self._entry_matrix
            or self._matrix_reconnect_stopped
            or self._matrix_reconnect_active
        ):
            return
        self._matrix_reconnect_active = True
        try:
            self._matrix_reconnect_task = self.hass.async_create_task(
                self._async_matrix_reconnect_loop()
            )
        except Exception:
            self._matrix_reconnect_active = False
            raise

    def _stop_matrix_reconnect(self) -> None:
        self._matrix_reconnect_stopped = True
        self.last_update_success = False
        self.async_update_listeners()
        _LOGGER.warning(
            "Matrix reconnect for %s stopped after %s failed connection attempts; "
            "a power cycle may be required",
            self.address,
            self._matrix_failures,
        )
        async_set_issue(
            self.hass,
            self.config_entry,
            MATRIX_RECONNECT_STOPPED,
            True,
            attempts=str(self._matrix_failures),
        )

    async def _async_matrix_reconnect_loop(self) -> None:
        try:
            while not self._matrix_closing:
                try:
                    if not self.is_ble_visible():
                        self._matrix_failures = 0
                        await self._matrix_sleep(_MATRIX_RECONNECT_IDLE_SECONDS)
                        continue
                    await self.async_refresh()
                    if (
                        self.last_update_success
                        and isinstance(self.client, MatrixClient)
                        and self.client.resolved
                    ):
                        if await self._async_matrix_reapply():
                            self._matrix_failures = 0
                            self._matrix_reapply_failures = 0
                            return
                        self._matrix_reapply_failures += 1
                        if self._matrix_reapply_failures >= _MATRIX_RECONNECT_MAX_FAILURES:
                            _LOGGER.warning(
                                "Matrix reconnect for %s cooling down for %ss "
                                "after %s failed media attempts",
                                self.address,
                                _MATRIX_RECONNECT_COOLDOWN_SECONDS,
                                self._matrix_reapply_failures,
                            )
                            await self._matrix_sleep(_MATRIX_RECONNECT_COOLDOWN_SECONDS)
                            self._matrix_reapply_failures = 0
                            continue
                        await self._matrix_sleep(
                            matrix_backoff_delay(self._matrix_reapply_failures)
                        )
                        continue
                    self._matrix_failures += 1
                    if self._matrix_failures >= _MATRIX_RECONNECT_MAX_FAILURES:
                        self._stop_matrix_reconnect()
                        return
                    await self._matrix_sleep(matrix_backoff_delay(self._matrix_failures))
                except asyncio.CancelledError:
                    raise
                except Exception as err:
                    _LOGGER.warning("Matrix reconnect for %s stopped: %s", self.address, err)
                    connected = isinstance(self.client, MatrixClient) and self.client.resolved
                    if not connected:
                        self._matrix_failures += 1
                        if self._matrix_failures >= _MATRIX_RECONNECT_MAX_FAILURES:
                            self._stop_matrix_reconnect()
                            return
                        await self._matrix_sleep(matrix_backoff_delay(self._matrix_failures))
                        continue
                    self._matrix_reapply_failures += 1
                    if self._matrix_reapply_failures >= _MATRIX_RECONNECT_MAX_FAILURES:
                        _LOGGER.warning(
                            "Matrix reconnect for %s cooling down after unexpected error",
                            self.address,
                        )
                        await self._matrix_sleep(_MATRIX_RECONNECT_COOLDOWN_SECONDS)
                        self._matrix_reapply_failures = 0
                    else:
                        await self._matrix_sleep(
                            matrix_backoff_delay(self._matrix_reapply_failures)
                        )
        finally:
            self._matrix_reconnect_active = False

    async def _async_matrix_delay(self, delay: float) -> None:
        await self._matrix_sleep(delay)

    async def _async_matrix_reapply(self) -> bool:
        if (
            not self.matrix_reapply_media
            or not self._matrix_media_active
            or self._matrix_last_gif is None
        ):
            return True
        try:
            await self._async_command(
                "upload_gif",
                self._matrix_last_gif,
                speed=self.matrix_speed,
                _timeout=_UPLOAD_TIMEOUT_SECONDS,
                _retry=False,
            )
        except Exception as err:
            _LOGGER.warning("Could not re-apply media on Matrix panel %s: %s", self.address, err)
            return False
        return True

    def _apply_curtain_assumed(self, state: LightState) -> LightState:
        """Add the color and brightness the curtain never reports.

        The last command sent is used: brightness always, and the color only while the
        device reports color mode. Effects and animations carry no color. Power and
        mode come from the device, so the state is not assumed for that reason.
        """
        client = self.client
        if not isinstance(client, LightClient) or not client.is_curtain:
            return state
        if state.mode == curtain_c2.MODE_DIY and state.speed:
            self._last_animation_speed = state.speed
        percent = client.curtain_percent
        if percent is not None:
            state.brightness = round(percent * 255 / 100)
        if (
            state.mode == curtain_c2.MODE_COLOR
            and client.curtain_rgb is not None
            and percent is not None
        ):
            state.rgb = client.curtain_rgb
            state.white = 0
        return state

    async def _refresh_after_assumed_deadline(self, deadline: float) -> None:
        await asyncio.sleep(max(0, deadline - asyncio.get_running_loop().time()))
        if self._assumed_rgb_deadline != deadline:
            return
        if self.on_demand and not (self.client is not None and self.client.connected):
            # Don't reconnect just to confirm. Stop showing the guessed color
            # over polled state, but keep the state marked assumed until a real
            # read (the next command or idle poll) settles it.
            self._clear_assumed_rgb()
            return
        await self.async_request_refresh()

    async def _refresh_after_command(self, generation: int) -> None:
        await asyncio.sleep(_CONFIRMATION_DELAY_SECONDS)
        if self._confirmation_generation == generation:
            await self.async_request_refresh()

    def _request_confirmation(self) -> None:
        self._confirmation_generation += 1
        self.hass.async_create_task(self._refresh_after_command(self._confirmation_generation))
        if self._assumed_rgb_deadline is not None:
            self.hass.async_create_task(
                self._refresh_after_assumed_deadline(self._assumed_rgb_deadline)
            )

    async def _async_reset_connection(self, *, clear_cache: bool = False) -> None:
        """Drop the BLE connection so the next operation reconnects from scratch."""
        if self.client is None:
            return
        if clear_cache and not isinstance(self.client, MatrixClient):
            await self.client.clear_cache()
        with suppress(Exception):
            async with asyncio.timeout(_DISCONNECT_TIMEOUT_SECONDS):
                await self.client.disconnect()

    def _probe_backoff_active(self) -> bool:
        return (
            self._next_probe_at is not None
            and asyncio.get_running_loop().time() < self._next_probe_at
        )

    def _record_probe_failure(self) -> None:
        self._probe_failures += 1
        delay = min(
            _PROBE_BACKOFF_BASE_SECONDS * 2 ** (self._probe_failures - 1),
            _PROBE_BACKOFF_MAX_SECONDS,
        )
        self._next_probe_at = asyncio.get_running_loop().time() + delay

    def _record_success(self) -> None:
        self._consecutive_failures = 0
        self._probe_failures = 0
        self._next_probe_at = None
        if not self._was_available:
            _LOGGER.info("Surplife BLE device %s is now available", self.address)
            self._was_available = True

    @staticmethod
    def _operation_timeout(client: LightClient) -> float:
        return _OPERATION_TIMEOUT_SECONDS if client.resolved else _PROBE_TIMEOUT_SECONDS

    async def _async_poll(self) -> LightState:
        client = await self._async_get_client(attempts=1)
        if isinstance(client, MatrixClient):
            state = await client.query_state()
            if state is None:
                raise UpdateFailed("Matrix panel did not report a state after handshake")
            return state
        was_resolved = client.resolved
        async with asyncio.timeout(self._operation_timeout(client)):
            # Once resolved, the lamp answers on FF02 notifications; polling every
            # readable characteristic after a slow reply only adds GATT traffic.
            state = await client.query_state(allow_reads=not was_resolved)
        if state is None:
            raise UpdateFailed("device did not return a supported state frame")
        if not client.resolution or not client.resolution.repeatable:
            raise UpdateFailed("device state response could not be repeated")
        if self.library is not None:
            await self.library.async_set_device_info(
                is_curtain=client.is_curtain,
                product_id=client.resolution.product_id,
            )
        await self._async_fetch_strip_profile(client)
        return state

    async def _async_fetch_strip_profile(self, client: LightClient) -> None:
        """Ask a symphony lamp once for its segment count; it is optional."""
        if (
            self._strip_profile_attempted
            or client.resolution is None
            or client.resolution.codec != "iotbt-ea81"
            or client.strip_profile is not None
        ):
            return
        self._strip_profile_attempted = True
        try:
            profile = await client.query_strip_profile()
        except (BleakError, RuntimeError, TimeoutError) as err:
            _LOGGER.debug("Strip profile query for %s failed: %s", self.address, err)
            return
        if profile is not None:
            _LOGGER.debug("Surplife BLE device %s strip profile: %s", self.address, profile)

    def _end_operation(self) -> None:
        self._push_quiet_until = asyncio.get_running_loop().time() + _PUSH_QUIET_SECONDS

    def _async_handle_packet(self, packet: bytes) -> None:
        """Apply a state frame the lamp sent on its own (a remote, the app, a power cycle).

        Frames that arrive during or just after a poll or command belong to it and
        are left to it.
        """
        client = self.client
        if (
            client is None
            or self._operation_lock.locked()
            or asyncio.get_running_loop().time() < self._push_quiet_until
        ):
            return
        state = cast(LightClient, client).accept_pushed_state(packet)
        if state is None:
            return
        if self.data is not None and state.raw_hex == self.data.raw_hex:
            return
        _LOGGER.debug("Surplife BLE device %s pushed state %s", self.address, state.raw_hex)
        previous = self.data
        self._record_success()
        self.async_set_updated_data(self._apply_curtain_assumed(self._reconcile_assumed_rgb(state)))
        if previous is not None:
            if state.power != previous.power:
                kind = EXTERNAL_TURNED_ON if state.power else EXTERNAL_TURNED_OFF
            else:
                kind = EXTERNAL_CHANGED
            self._async_fire_external_change(kind)

    def async_add_external_listener(self, listener: Callable[[str], None]) -> Callable[[], None]:
        """Call ``listener`` with the change type whenever the light changes on its own."""
        self._external_listeners.append(listener)
        return lambda: self._external_listeners.remove(listener)

    def _async_fire_external_change(self, kind: str) -> None:
        """Tell the event entity and device triggers that the light changed on its own.

        The lamp reports the new state, not what changed it, so a press of its
        button, a remote and the Surplife app all look the same.
        """
        from .device import async_get_light_device

        for listener in list(self._external_listeners):
            listener(kind)
        device = async_get_light_device(self.hass, self.address, self.config_entry.entry_id)
        if device is not None:
            self.hass.bus.async_fire(EVENT_EXTERNAL_CHANGE, {"device_id": device.id, "type": kind})

    async def _async_update_data(self) -> LightState:
        previous = self.data
        try:
            state = await self._async_locked_update()
        finally:
            self._end_operation()
        if previous is not None and previous.power is not None and state.power is not None:
            if state.power != previous.power:
                # Home Assistant didn't send it: every command updates ``data``.
                # Fire once the refresh has stored the new state, so automations see it.
                self.hass.loop.call_soon(
                    self._async_fire_external_change,
                    EXTERNAL_TURNED_ON if state.power else EXTERNAL_TURNED_OFF,
                )
        return state

    async def _async_locked_update(self) -> LightState:
        async with self._operation_lock:
            if self._entry_matrix:
                try:
                    state = await self._async_poll()
                except Exception as err:
                    await self._async_reset_connection()
                    self._schedule_matrix_reconnect()
                    raise UpdateFailed(_failure_reason(err)) from err
                self._record_success()
                return state
            self._cancel_disconnect_timer()
            client = self.client
            if client is not None and not client.resolved and self._probe_backoff_active():
                # Probing writes a burst of guessed frames. Repeating it on every
                # poll keeps the lamp busy and can make it disconnect.
                raise UpdateFailed("waiting before identifying the device again")
            try:
                state = await self._async_poll()
            except Exception as err:
                return await self._async_handle_poll_failure(err)
            self._record_success()
            self._schedule_disconnect()
            return self._apply_curtain_assumed(self._reconcile_assumed_rgb(state))

    async def _async_handle_poll_failure(self, err: Exception) -> LightState:
        self._consecutive_failures += 1
        if (
            self.client is not None
            and not self.client.resolved
            and not isinstance(err, ConnectionFailed)
        ):
            # Only a probe that ran and failed backs off. A lamp that could not
            # be reached was never sent probe frames, so retry it on the next poll.
            self._record_probe_failure()
        if isinstance(err, BleakError):
            # Stale cached services make every write fail the same way, so drop
            # them along with the link.
            await self._async_reset_connection(clear_cache=True)
        elif self._consecutive_failures >= _RECONNECT_AFTER_FAILURES:
            _LOGGER.debug(
                "Surplife BLE device %s failed %s polls in a row; reconnecting",
                self.address,
                self._consecutive_failures,
            )
            await self._async_reset_connection()

        if self.data is not None and self._consecutive_failures < _TOLERATED_FAILURES:
            _LOGGER.debug(
                "Surplife BLE poll of %s failed (%s/%s), keeping last state: %s",
                self.address,
                self._consecutive_failures,
                _TOLERATED_FAILURES,
                err,
            )
            return replace(self.data, assumed=True)

        reason = _failure_reason(err)
        if self._was_available:
            _LOGGER.warning("Surplife BLE device %s is unavailable: %s", self.address, reason)
            self._was_available = False
        if isinstance(err, UpdateFailed):
            raise err
        raise UpdateFailed(reason) from err

    async def _async_run_command(
        self, method: str, *args: Any, _timeout: float | None = None, **kwargs: Any
    ) -> None:
        client = await self._async_get_client(
            attempts=_COMMAND_CONNECT_ATTEMPTS, start_cooldown=True
        )
        async with asyncio.timeout(_timeout or self._operation_timeout(cast(LightClient, client))):
            if not client.resolution or not client.resolution.repeatable:
                await client.query_state()
            await getattr(client, method)(*args, **kwargs)

    async def _async_command(
        self,
        method: str,
        *args: Any,
        _timeout: float | None = None,
        _retry: bool = True,
        **kwargs: Any,
    ) -> LightState:
        """Run a client command under the device lock.

        ``_timeout`` overrides the operation timeout for long commands (uploads), and
        ``_retry=False`` skips the reconnect-and-retry so a flash write is not repeated.
        """
        if _timeout is not None:
            kwargs["_timeout"] = _timeout
        try:
            return await self._async_locked_command(method, *args, _retry=_retry, **kwargs)
        except ControlLocked as err:
            raise locked(err) from err
        except Exception as err:
            if self.is_matrix and not isinstance(err, ValueError):
                await self._async_reset_connection()
                self._schedule_matrix_reconnect()
            raise
        finally:
            self._end_operation()

    async def _async_locked_command(
        self, method: str, *args: Any, _retry: bool, **kwargs: Any
    ) -> LightState:
        async with self._operation_lock:
            if self.is_matrix:
                timeout = kwargs.pop("_timeout", None) or _MATRIX_COMMAND_TIMEOUT_SECONDS
                client = await self._async_get_client(attempts=1)
                async with asyncio.timeout(timeout):
                    await getattr(client, method)(*args, **kwargs)
                assert client.state is not None
                self._matrix_failures = 0
                self._matrix_reapply_failures = 0
                self._record_success()
                self.async_set_updated_data(client.state)
                return client.state
            self._cancel_disconnect_timer()
            if self._connect_cooldown_active():
                # Commands queued behind a failed connection would each make
                # their own attempt. Fail them now; the next poll reconnects.
                raise ConnectionFailed(
                    f"Bluetooth device {self.address} is not reachable right now"
                )
            try:
                await self._async_run_command(method, *args, **kwargs)
            except ConnectionFailed:
                # Connecting already used all of its attempts. Retrying would
                # double how long the command and everything queued behind it wait.
                raise
            except (BleakError, TimeoutError, OSError) as err:
                if not _retry:
                    await self._async_reset_connection(clear_cache=isinstance(err, BleakError))
                    self._schedule_disconnect()
                    raise
                _LOGGER.debug("Command %s failed, reconnecting and retrying: %s", method, err)
                await self._async_reset_connection(clear_cache=isinstance(err, BleakError))
                try:
                    await self._async_run_command(method, *args, **kwargs)
                except Exception:
                    self._schedule_disconnect()
                    raise
            except Exception:
                self._schedule_disconnect()
                raise
            assert self.client is not None and self.client.state is not None
            self._record_success()
            self.async_set_updated_data(self.client.state)
            self._schedule_disconnect()
            return self.client.state

    async def async_set_segments(
        self, colors: list[tuple[int, int, int]], brightness: int | None
    ) -> None:
        if self.is_matrix:
            raise ValueError("Matrix panels do not support addressable segments")
        if brightness is None:
            brightness = self.data.brightness if self.data and self.data.brightness else 255
        if self.data is not None and self.data.power is False:
            # Segment writes are not known to wake the lamp; power it on first.
            await self.async_set_power(True)
        await self._async_command(
            "set_segments", colors, brightness=max(1, round(brightness / 255 * 100))
        )
        self._clear_assumed_rgb()

    @property
    def segment_count(self) -> int:
        client = self.client
        if client is None or isinstance(client, MatrixClient):
            return 20
        return client.segment_count

    def segment_colors(self) -> list[tuple[int, int, int]] | None:
        """What each segment shows now, or None when the lamp is off or white."""
        state = self.data
        if state is None or not state.power or (state.white and state.white > 0):
            return None
        if self.animation is not None or state.animation_model is not None:
            return None
        if self.pixels is not None:
            return None
        segments = self.client.segments if self.client is not None else None
        if segments is not None:
            return [tuple(rgb) for rgb in segments]  # type: ignore[misc]
        if state.rgb is None or max(state.rgb) == 0:
            return None
        # The reported color is already dimmed by the lamp brightness; segments
        # carry the full color and the lamp brightness applies on top.
        peak = max(state.rgb)
        full = tuple(round(part * 255 / peak) for part in state.rgb)
        return [full] * self.segment_count  # type: ignore[list-item]

    async def async_set_preset(self, name: str, brightness: int | None = None) -> None:
        await self.async_set_segments(preset_colors(name, self.segment_count), brightness)

    @property
    def animation(self) -> AnimationCommand | None:
        """The animation this integration started, while the lamp still runs it."""
        if self.client is None or isinstance(self.client, MatrixClient):
            return None
        return self.client.animation

    def animation_name(self) -> str | None:
        """Name of the animation the lamp is running, including ones started elsewhere."""
        if self.animation is not None:
            return self.animation.name
        state = self.data
        if state is None or state.animation_model is None:
            return None
        animation = animation_for_model(state.animation_model)
        return animation.name if animation is not None else None

    async def async_set_animation(
        self,
        name: str,
        *,
        brightness: int | None = None,
        speed: int | None = None,
        density: int | None = None,
        direction: str | None = None,
        colors: list[tuple[int, int, int]] | None = None,
        background: tuple[int, int, int] | None = None,
    ) -> None:
        """Start a built-in animation; unset options keep the running animation's."""
        await self.async_send_animation(
            self.animation_command(
                name,
                brightness=brightness,
                speed=speed,
                density=density,
                direction=direction,
                colors=colors,
                background=background,
            )
        )

    def animation_command(
        self,
        name: str,
        *,
        brightness: int | None = None,
        speed: int | None = None,
        density: int | None = None,
        direction: str | None = None,
        colors: list[tuple[int, int, int]] | None = None,
        background: tuple[int, int, int] | None = None,
    ) -> AnimationCommand:
        """The command for a built-in animation; unset options keep the running one's."""
        animation = animation_named(name)
        current = self.animation
        if brightness is None:
            brightness = self.data.brightness if self.data and self.data.brightness else 255
        if direction is not None and direction not in DIRECTIONS:
            raise ValueError(f"unknown direction {direction!r}")
        return AnimationCommand(
            model=animation.model,
            colors=tuple(colors) if colors else (current.colors if current else DEFAULT_COLORS),
            background=background or (current.background if current else (0, 0, 0)),
            brightness=max(1, round(brightness / 255 * 100)),
            speed=speed if speed is not None else (current.speed if current else DEFAULT_SPEED),
            density=density if density is not None else animation.density,
            direction=(
                DIRECTIONS[direction]
                if direction is not None
                else (current.direction if current else DIRECTIONS["right"])
            ),
            model_expand=animation.model_expand,
            name=animation.name,
        )

    async def async_set_mood(self, name: str, brightness: int | None = None) -> None:
        """Play one of the app's scenes; ``brightness`` is 0-255 (default: the light's)."""
        mood = mood_named(name)
        if brightness is None:
            brightness = self.data.brightness if self.data and self.data.brightness else 255
        await self.async_send_animation(mood.command(max(1, round(brightness / 255 * 100))))

    async def async_send_animation(self, command: AnimationCommand) -> None:
        """Send a complete animation command (a built-in one or a saved effect)."""
        if self.data is not None and self.data.power is False:
            await self.async_set_power(True)
        await self._async_command("set_animation", command)
        self._clear_assumed_rgb()

    @property
    def pixels(self) -> PixelCommand | None:
        """The pixel drawing this integration sent, while nothing else replaced it."""
        if self.client is None or self.data is None or self.data.power is False:
            return None
        return getattr(self.client, "pixels", None)

    @property
    def point_count(self) -> int:
        client = self.client
        if client is None or isinstance(client, MatrixClient):
            return IOTBT_PIXEL_POINTS
        return client.point_count

    async def async_set_pixels(self, command: PixelCommand) -> None:
        """Draw one color per LED point (the app's Scribble)."""
        if self.data is not None and self.data.power is False:
            await self.async_set_power(True)
        await self._async_command("set_pixels", command)
        self._clear_assumed_rgb()

    async def async_play_playlist(self, steps: list[tuple[AnimationCommand, int]]) -> None:
        """Have the lamp cycle through animations, each for its number of seconds."""
        if self.data is not None and self.data.power is False:
            await self.async_set_power(True)
        await self._async_command("play_playlist", steps)
        self._clear_assumed_rgb()

    async def async_set_segment_color(self, index: int, rgb: tuple[int, int, int]) -> None:
        """Change one segment, coalescing bursts (scenes) into one lamp write."""
        count = self.segment_count
        if not 0 <= index < count:
            raise ValueError(f"segment {index + 1} is outside 1-{count}")
        if self._segment_target is None or len(self._segment_target) != count:
            self._segment_target = self.segment_colors() or [(0, 0, 0)] * count
        self._segment_target[index] = tuple(rgb)  # type: ignore[assignment]
        self._segment_generation += 1
        generation = self._segment_generation
        await asyncio.sleep(_SEGMENT_COALESCE_SECONDS)
        async with self._segment_lock:
            if self._segment_sent_generation >= generation:
                return
            target = list(self._segment_target)
            sent = self._segment_generation
            try:
                if any(target_rgb != (0, 0, 0) for target_rgb in target):
                    await self.async_set_segments(target, None)
                else:
                    await self.async_set_power(False)
            finally:
                self._segment_sent_generation = sent
                if self._segment_generation == sent:
                    self._segment_target = None

    async def async_set_power(self, turn_on: bool) -> None:
        await self._async_command("set_power", turn_on)

    async def async_set_rgb(self, rgb: tuple[int, int, int], brightness: int | None) -> None:
        if brightness is None:
            brightness = 255
        state = await self._async_command(
            "set_rgb", *rgb, brightness=max(1, round(brightness / 255 * 100))
        )
        if self.is_curtain:
            self._request_confirmation()
            return
        if state.assumed and state.rgb is not None and state.brightness is not None:
            self._assumed_rgb = state.rgb
            self._assumed_rgb_brightness = state.brightness
            self._assumed_rgb_deadline = asyncio.get_running_loop().time() + _ASSUMED_RGB_SECONDS
            self._request_confirmation()
        else:
            self._clear_assumed_rgb()

    async def async_set_white(self, brightness: int | None) -> None:
        if brightness is None:
            brightness = 255
        await self._async_command("set_white", max(1, round(brightness / 255 * 100)))
        self._clear_assumed_rgb()
        self._request_confirmation()

    async def async_set_brightness(self, brightness: int | None) -> None:
        if brightness is None:
            brightness = 255
        state = await self._async_command("set_brightness", max(1, round(brightness / 255 * 100)))
        if self.is_matrix:
            return
        if self.is_curtain:
            self._request_confirmation()
            return
        if state.assumed:
            if not state.white and state.rgb is not None and state.brightness is not None:
                self._assumed_rgb = state.rgb
                self._assumed_rgb_brightness = state.brightness
                self._assumed_rgb_deadline = (
                    asyncio.get_running_loop().time() + _ASSUMED_RGB_SECONDS
                )
            else:
                self._clear_assumed_rgb()
            self._request_confirmation()
        else:
            self._clear_assumed_rgb()

    async def async_set_matrix_speed(self, speed: int) -> None:
        if not 1 <= speed <= 100:
            raise ValueError("Matrix speed must be between 1 and 100")
        await self._async_command("set_speed", speed)
        self._matrix_speed = speed
        self.async_update_listeners()

    async def async_set_matrix_clock(self, style: int) -> None:
        if style not in range(8):
            raise ValueError("Matrix clock style must be between 0 and 7")
        await self._async_command("set_clock", style)
        self._matrix_clock_style = style
        self._matrix_media_active = False
        self._matrix_media_title = None
        self._matrix_last_gif = None
        self.async_update_listeners()

    async def async_upload_matrix_media(self, data: bytes, name: str) -> None:
        if not self.is_matrix:
            raise ValueError("this device is not a Matrix panel")
        mode = self.matrix_scale_mode
        if mode not in MATRIX_SCALE_MODES:
            mode = DEFAULT_MATRIX_SCALE_MODE
        width, height = self.matrix_grid_size
        encoded = await self.hass.async_add_executor_job(
            partial(encode_image, data, width, height, cast(ScaleMode, mode))
        )
        if self.data is not None and self.data.power is False:
            await self.async_set_power(True)
        speed = self.matrix_speed
        await self._async_command(
            "upload_gif",
            encoded,
            speed=speed,
            _timeout=_UPLOAD_TIMEOUT_SECONDS,
            _retry=False,
        )
        self._matrix_speed = speed
        self._matrix_last_gif = encoded
        self._matrix_media_title = name
        self._matrix_media_active = True
        self._matrix_clock_style = None
        self.async_update_listeners()

    def _curtain_speed(self) -> int:
        """Reuse the speed the device reports for an effect or animation, else 50."""
        state = self.data
        if state is not None and state.speed:
            return max(1, min(100, state.speed))
        return 50

    def curtain_percent(self, brightness_percent: int | None = None) -> int:
        """Use ``brightness_percent``, else the last brightness sent, else full."""
        if brightness_percent is not None:
            return max(1, min(100, brightness_percent))
        client = self.client
        if client is None or isinstance(client, MatrixClient):
            return 100
        return client.curtain_percent if client.curtain_percent else 100

    def _curtain_play_mode(self) -> int:
        """Keep the play mode the device reports while an animation plays, else mode 1."""
        state = self.data
        if state is not None and state.mode == curtain_c2.MODE_DIY and state.play_mode is not None:
            return state.play_mode
        return curtain_c2.DEFAULT_PLAY_MODE

    @property
    def animation_speed(self) -> int:
        """Speed of the playing animation, or the last one seen or sent (default 50)."""
        state = self.data
        if state is not None and state.mode == curtain_c2.MODE_DIY and state.speed:
            return state.speed
        return self._last_animation_speed

    async def async_play_star_show(self, name: str, brightness_percent: int | None) -> None:
        """Play one of the IOTBT star's built-in shows."""
        await self._async_command("play_star_show", name, brightness_percent)

    async def async_set_effect(self, effect_id: int, brightness_percent: int | None = None) -> None:
        """Start a built-in curtain effect."""
        await self._async_command(
            "set_effect",
            effect_id,
            self._curtain_speed(),
            self.curtain_percent(brightness_percent),
        )
        self._request_confirmation()

    async def async_play_animation(
        self,
        mode: int | None = None,
        speed: int | None = None,
        brightness_percent: int | None = None,
    ) -> None:
        """Play the animation stored in the curtain's flash (``E2 09``).

        Mode 0 and 1 loop all frames and mode 2 and up hold frame 1. Missing arguments
        keep the current play mode and speed, and the last brightness.
        """
        speed = speed if speed is not None else self.animation_speed
        self._last_animation_speed = speed
        await self._async_command(
            "play_animation",
            mode if mode is not None else self._curtain_play_mode(),
            speed,
            self.curtain_percent(brightness_percent),
        )
        self._request_confirmation()

    async def async_build_upload(
        self, frames: list[list[tuple[int, int, int]]]
    ) -> list[curtain_c2.UploadStep]:
        """Build and calibrate upload steps off the event loop."""
        width, height = self.curtain_grid_size
        return await self.hass.async_add_executor_job(
            partial(
                curtain_c2.build_upload,
                frames,
                self.calibration,
                width=width,
                height=height,
            )
        )

    async def async_upload_animation(
        self,
        frames: list[list[tuple[int, int, int]]],
        *,
        mode: int,
        speed: int,
        brightness_percent: int,
        title: str | None = None,
        preview_png: bytes | None = None,
        entry_id: str | None = None,
        steps: Sequence[curtain_c2.UploadStep] | None = None,
    ) -> None:
        """Write frames to the curtain's flash and play them. This wears the flash.

        ``title`` and ``preview_png`` are kept in memory for the Screen entities.
        ``entry_id`` is the saved effect the frames come from, if any.
        """
        if steps is None:
            steps = await self.async_build_upload(frames)
        digest = upload_digest(step.payload for step in steps)
        try:
            await self._async_command(
                "upload_curtain_animation",
                frames,
                _timeout=_UPLOAD_TIMEOUT_SECONDS,
                _retry=False,
                mode=mode,
                speed=speed,
                brightness=brightness_percent,
                steps=steps,
            )
        except Exception:
            if self.library is not None:
                await self.library.async_set_flash(None, None)
            raise
        self._last_animation_speed = speed
        self.set_preview(title, preview_png)
        if self.library is not None:
            await self.library.async_set_flash(digest, entry_id)
        self._request_confirmation()
        self.async_update_listeners()

    def upload_digest(self, frames: list[list[tuple[int, int, int]]]) -> str:
        """Fingerprint of the bytes an upload of ``frames`` would write to flash."""
        width, height = self.curtain_grid_size
        steps = curtain_c2.build_upload(frames, self.calibration, width=width, height=height)
        return upload_digest(step.payload for step in steps)

    def set_preview(self, title: str | None, preview_png: bytes | None) -> None:
        """Show what the curtain plays in the Screen entities (kept in memory)."""
        self.animation_title = title
        self.preview_png = preview_png
        self.preview_updated = datetime.now(UTC)

    async def async_disconnect(self) -> None:
        self._matrix_closing = True
        self._cancel_disconnect_timer()
        if self._disconnect_task is not None and not self._disconnect_task.done():
            self._disconnect_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._disconnect_task
        self._disconnect_task = None
        reconnect_task = self._matrix_reconnect_task
        if reconnect_task is not None and not reconnect_task.done():
            reconnect_task.cancel()
            with suppress(asyncio.CancelledError):
                await reconnect_task
        self._matrix_reconnect_task = None
        await self._async_reset_connection()
