from __future__ import annotations

import asyncio
import importlib
import logging
import sys
from datetime import timedelta
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from custom_components.surplife_ble.core.models import LightState


@pytest.fixture(autouse=True)
def _clear_coordinator_module() -> Any:
    yield
    sys.modules.pop("custom_components.surplife_ble.coordinator", None)
    sys.modules.pop("custom_components.surplife_ble.issues", None)
    sys.modules.pop("custom_components.surplife_ble.errors", None)


def _load_coordinator(monkeypatch: pytest.MonkeyPatch) -> Any:
    homeassistant = ModuleType("homeassistant")
    components = ModuleType("homeassistant.components")
    bluetooth = ModuleType("homeassistant.components.bluetooth")
    config_entries = ModuleType("homeassistant.config_entries")
    const = ModuleType("homeassistant.const")
    core = ModuleType("homeassistant.core")
    helpers = ModuleType("homeassistant.helpers")
    update_coordinator = ModuleType("homeassistant.helpers.update_coordinator")
    issue_registry = ModuleType("homeassistant.helpers.issue_registry")
    exceptions = ModuleType("homeassistant.exceptions")

    class HomeAssistantError(Exception):
        def __init__(self, *args: object, **kwargs: object) -> None:
            super().__init__(*args)
            self.translation_key = kwargs.get("translation_key")

    class ServiceValidationError(HomeAssistantError):
        pass

    exceptions.HomeAssistantError = HomeAssistantError  # type: ignore[attr-defined]
    exceptions.ServiceValidationError = ServiceValidationError  # type: ignore[attr-defined]
    issue_registry.IssueSeverity = SimpleNamespace(WARNING="warning")  # type: ignore[attr-defined]
    issue_registry.issues = {}  # type: ignore[attr-defined]
    issue_registry.async_create_issue = (  # type: ignore[attr-defined]
        lambda _hass, _domain, issue_id, **kwargs: issue_registry.issues.__setitem__(
            issue_id, kwargs
        )
    )
    issue_registry.async_delete_issue = (  # type: ignore[attr-defined]
        lambda _hass, _domain, issue_id: issue_registry.issues.pop(issue_id, None)
    )

    class DataUpdateCoordinator:
        @classmethod
        def __class_getitem__(cls, _item: object) -> type[DataUpdateCoordinator]:
            return cls

        def __init__(
            self,
            hass: object,
            _logger: logging.Logger,
            *,
            config_entry: object,
            **kwargs: object,
        ) -> None:
            self.hass = hass
            self.config_entry = config_entry
            self.update_interval = kwargs.get("update_interval")
            self.listener_updates = 0
            self.last_update_success = True
            self.data = None
            self._listeners: dict[int, object] = {}
            self.scheduled: timedelta | None = None

        def _async_unsub_refresh(self) -> None:
            self.scheduled = None

        def _schedule_refresh(self) -> None:
            self.scheduled = self.update_interval

        async def async_request_refresh(self) -> None:
            return None

        def async_set_updated_data(self, data: LightState) -> None:
            self.data = data

        def async_update_listeners(self) -> None:
            self.listener_updates += 1

    class UpdateFailed(Exception):
        pass

    bluetooth.async_ble_device_from_address = lambda *_args, **_kwargs: None  # type: ignore[attr-defined]
    config_entries.ConfigEntry = object  # type: ignore[attr-defined]
    const.CONF_ADDRESS = "address"  # type: ignore[attr-defined]
    core.HomeAssistant = object  # type: ignore[attr-defined]
    update_coordinator.DataUpdateCoordinator = DataUpdateCoordinator  # type: ignore[attr-defined]
    update_coordinator.UpdateFailed = UpdateFailed  # type: ignore[attr-defined]
    components.bluetooth = bluetooth  # type: ignore[attr-defined]
    homeassistant.components = components  # type: ignore[attr-defined]
    homeassistant.config_entries = config_entries  # type: ignore[attr-defined]
    homeassistant.const = const  # type: ignore[attr-defined]
    homeassistant.core = core  # type: ignore[attr-defined]
    homeassistant.exceptions = exceptions  # type: ignore[attr-defined]
    homeassistant.helpers = helpers  # type: ignore[attr-defined]
    helpers.update_coordinator = update_coordinator  # type: ignore[attr-defined]
    helpers.issue_registry = issue_registry  # type: ignore[attr-defined]

    for name, module in {
        "homeassistant": homeassistant,
        "homeassistant.components": components,
        "homeassistant.components.bluetooth": bluetooth,
        "homeassistant.config_entries": config_entries,
        "homeassistant.const": const,
        "homeassistant.core": core,
        "homeassistant.helpers": helpers,
        "homeassistant.helpers.update_coordinator": update_coordinator,
        "homeassistant.helpers.issue_registry": issue_registry,
        "homeassistant.exceptions": exceptions,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    sys.modules.pop("custom_components.surplife_ble.coordinator", None)
    sys.modules.pop("custom_components.surplife_ble.errors", None)
    return importlib.import_module("custom_components.surplife_ble.coordinator")


class FakeHass:
    def async_create_task(self, coroutine: object) -> None:
        coroutine.close()  # type: ignore[attr-defined]


class FakeEntry:
    title = "Test light"
    data = {"address": "DEVICE"}
    entry_id = "entry1"
    options: dict[str, Any] = {}


def test_current_ble_device_uses_home_assistant_best_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), FakeEntry())
    cached = object()
    current = object()
    coordinator._ble_device = cached
    monkeypatch.setattr(
        module.bluetooth,
        "async_ble_device_from_address",
        lambda *_args, **_kwargs: current,
    )

    assert coordinator._current_ble_device() is current


@pytest.mark.asyncio
async def test_assumed_rgb_is_cleared_when_poll_confirms_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), FakeEntry())
    coordinator._assumed_rgb = (0, 0, 255)
    coordinator._assumed_rgb_brightness = 102
    coordinator._assumed_rgb_deadline = asyncio.get_running_loop().time() + 5

    state = coordinator._reconcile_assumed_rgb(
        LightState(power=True, rgb=(0, 0, 102), brightness=102, white=0)
    )

    assert not state.assumed
    assert coordinator._assumed_rgb is None


@pytest.mark.asyncio
async def test_assumed_rgb_expires_and_returns_device_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), FakeEntry())
    coordinator._assumed_rgb = (0, 0, 255)
    coordinator._assumed_rgb_brightness = 102
    coordinator._assumed_rgb_deadline = asyncio.get_running_loop().time() - 1

    state = coordinator._reconcile_assumed_rgb(
        LightState(power=True, rgb=(102, 0, 0), brightness=102, white=0)
    )

    assert state.rgb == (102, 0, 0)
    assert not state.assumed
    assert coordinator._assumed_rgb is None


@pytest.mark.asyncio
async def test_background_confirmation_skips_superseded_commands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    monkeypatch.setattr(module, "_CONFIRMATION_DELAY_SECONDS", 0)
    coordinator = module.SurplifeCoordinator(FakeHass(), FakeEntry())
    refreshes = 0

    async def refresh() -> None:
        nonlocal refreshes
        refreshes += 1

    coordinator.async_request_refresh = refresh
    coordinator._confirmation_generation = 2
    await coordinator._refresh_after_command(1)
    await coordinator._refresh_after_command(2)
    assert refreshes == 1


@pytest.mark.asyncio
async def test_command_does_not_retry_programming_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), FakeEntry())
    calls = 0

    class FakeClient:
        resolved = True
        resolution = SimpleNamespace(repeatable=True, codec="classic-8byte")
        state = LightState()

        async def set_rgb(self) -> None:
            nonlocal calls
            calls += 1
            raise ValueError("invalid command")

    client = FakeClient()

    async def get_client(**_kwargs: object) -> FakeClient:
        return client

    coordinator._async_get_client = get_client
    with pytest.raises(ValueError, match="invalid command"):
        await coordinator._async_command("set_rgb")
    assert calls == 1


class PollingFakeClient:
    """A resolved client whose state queries can be made to fail."""

    is_curtain = False

    def __init__(self) -> None:
        self.resolved = True
        self.resolution = SimpleNamespace(repeatable=True, codec="classic-8byte")
        self.state = LightState(power=True, brightness=100)
        self.error: Exception | None = None
        self.queries = 0
        self.disconnects = 0
        self.cache_clears = 0

    async def query_state(self, **_kwargs: object) -> LightState | None:
        self.queries += 1
        if self.error is not None:
            raise self.error
        return self.state

    async def disconnect(self) -> None:
        self.disconnects += 1

    async def clear_cache(self) -> None:
        self.cache_clears += 1


def _polling_coordinator(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, Any, PollingFakeClient]:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), FakeEntry())
    client = PollingFakeClient()
    coordinator.client = client
    coordinator.data = None

    async def get_client(**_kwargs: object) -> PollingFakeClient:
        return client

    coordinator._async_get_client = get_client
    return module, coordinator, client


@pytest.mark.asyncio
async def test_silent_link_is_reconnected_and_last_state_is_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, coordinator, client = _polling_coordinator(monkeypatch)
    coordinator.data = await coordinator._async_update_data()

    client.error = module.UpdateFailed("device did not return a supported state frame")
    first = await coordinator._async_update_data()
    assert first.assumed and first.power
    assert client.disconnects == 0

    second = await coordinator._async_update_data()
    assert second.assumed
    assert client.disconnects == 1

    with pytest.raises(module.UpdateFailed):
        await coordinator._async_update_data()

    client.error = None
    recovered = await coordinator._async_update_data()
    assert not recovered.assumed
    assert coordinator._consecutive_failures == 0


@pytest.mark.asyncio
async def test_bleak_error_clears_cache_and_reconnects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, coordinator, client = _polling_coordinator(monkeypatch)
    client.error = module.BleakError("write failed")
    with pytest.raises(module.UpdateFailed):
        await coordinator._async_update_data()
    assert client.cache_clears == 1
    assert client.disconnects == 1


@pytest.mark.asyncio
async def test_a_timeout_is_reported_with_a_readable_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, coordinator, client = _polling_coordinator(monkeypatch)
    warnings: list[tuple[object, ...]] = []
    monkeypatch.setattr(module._LOGGER, "warning", lambda *args: warnings.append(args))
    coordinator._was_available = True
    client.error = TimeoutError()
    with pytest.raises(module.UpdateFailed, match="did not answer in time"):
        await coordinator._async_update_data()
    assert warnings[-1][-1] == "the light did not answer in time"


@pytest.mark.asyncio
async def test_unresolved_device_is_not_probed_on_every_poll(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, coordinator, client = _polling_coordinator(monkeypatch)
    client.resolved = False
    client.error = module.UpdateFailed("no supported state frame")
    with pytest.raises(module.UpdateFailed):
        await coordinator._async_update_data()
    with pytest.raises(module.UpdateFailed, match="waiting"):
        await coordinator._async_update_data()
    assert client.queries == 1

    coordinator._next_probe_at = asyncio.get_running_loop().time() - 1
    with pytest.raises(module.UpdateFailed):
        await coordinator._async_update_data()
    assert client.queries == 2
    # The wait doubles after each failed attempt.
    assert coordinator._next_probe_at - asyncio.get_running_loop().time() > 20


@pytest.mark.asyncio
async def test_probe_gets_a_longer_budget_than_a_resolved_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, coordinator, client = _polling_coordinator(monkeypatch)
    monkeypatch.setattr(module, "_OPERATION_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(module, "_PROBE_TIMEOUT_SECONDS", 1.0)

    async def slow_query(**_kwargs: object) -> LightState:
        await asyncio.sleep(0.05)
        return client.state

    client.query_state = slow_query
    client.resolved = False
    assert (await coordinator._async_update_data()).power

    client.resolved = True
    with pytest.raises(module.UpdateFailed):
        await coordinator._async_update_data()


class UnreachableFakeClient:
    """A client whose connection attempt never completes, like a lamp out of range."""

    is_curtain = False

    def __init__(self) -> None:
        self.connected = False
        self.resolved = True
        self.resolution = SimpleNamespace(repeatable=True, codec="classic-8byte")
        self.state = LightState(power=True)
        self.connects = 0
        # Number of connection attempts that hang before one succeeds.
        self.hang_attempts = 10**6

    def set_ble_device(self, *_args: object) -> None:
        return None

    async def connect(self) -> None:
        self.connects += 1
        if self.connects <= self.hang_attempts:
            await asyncio.sleep(3600)
        self.connected = True

    async def set_power(self, turn_on: bool) -> None:
        self.state.power = turn_on

    async def disconnect(self) -> None:
        self.connected = False

    async def clear_cache(self) -> None:
        return None


def _unreachable_coordinator(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Any, Any, UnreachableFakeClient]:
    module = _load_coordinator(monkeypatch)
    monkeypatch.setattr(module, "_CONNECT_ATTEMPT_TIMEOUT_SECONDS", 0.01)
    coordinator = module.SurplifeCoordinator(FakeHass(), FakeEntry())
    coordinator._ble_device = object()
    client = UnreachableFakeClient()
    coordinator.client = client
    return module, coordinator, client


@pytest.mark.asyncio
async def test_command_bounds_each_connection_attempt_and_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, coordinator, client = _unreachable_coordinator(monkeypatch)
    with pytest.raises(module.ConnectionFailed, match="2 attempt.*timed out"):
        await coordinator._async_command("set_power", True)
    # Every attempt hung and was cut off; the command did not start a third.
    assert client.connects == module._COMMAND_CONNECT_ATTEMPTS == 2


@pytest.mark.asyncio
async def test_command_succeeds_when_a_retried_connection_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _module, coordinator, client = _unreachable_coordinator(monkeypatch)
    client.hang_attempts = 1
    state = await coordinator._async_command("set_power", False)
    assert state.power is False
    assert client.connects == 2
    assert coordinator._connect_failed_at is None


@pytest.mark.asyncio
async def test_queued_commands_fail_fast_after_a_failed_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, coordinator, client = _unreachable_coordinator(monkeypatch)
    with pytest.raises(module.ConnectionFailed):
        await coordinator._async_command("set_power", True)
    with pytest.raises(module.ConnectionFailed, match="not reachable"):
        await coordinator._async_command("set_power", False)
    assert client.connects == 2

    # Once the cooldown has passed, a command makes its own attempts again.
    coordinator._connect_failed_at -= module._CONNECT_COOLDOWN_SECONDS
    client.hang_attempts = 0
    state = await coordinator._async_command("set_power", False)
    assert state.power is False
    assert client.connects == 3
    assert coordinator._connect_failed_at is None


@pytest.mark.asyncio
async def test_unreachable_unresolved_device_retries_on_every_poll(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, coordinator, client = _unreachable_coordinator(monkeypatch)
    client.resolved = False
    coordinator.data = None
    for _ in range(3):
        with pytest.raises(module.ConnectionFailed):
            await coordinator._async_update_data()
    # Failed connections never sent probe frames, so they must not back off.
    assert coordinator._next_probe_at is None
    assert client.connects == 3


@pytest.mark.asyncio
async def test_failed_poll_does_not_block_commands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, coordinator, client = _unreachable_coordinator(monkeypatch)
    coordinator.data = None
    with pytest.raises(module.ConnectionFailed):
        await coordinator._async_update_data()
    assert coordinator._connect_failed_at is None
    # The next command makes its own connection attempts instead of failing at once.
    client.hang_attempts = 0
    state = await coordinator._async_command("set_power", False)
    assert state.power is False
    assert client.connects == 2


@pytest.mark.asyncio
async def test_poll_reconnects_during_command_cooldown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, coordinator, client = _unreachable_coordinator(monkeypatch)
    with pytest.raises(module.ConnectionFailed):
        await coordinator._async_command("set_power", True)

    client.hang_attempts = 0

    async def query_state(**_kwargs: object) -> LightState:
        return client.state

    client.query_state = query_state
    coordinator.data = None
    assert (await coordinator._async_update_data()).power
    assert coordinator._connect_failed_at is None
    await coordinator._async_command("set_power", False)
    assert client.connects == 3


def _segment_coordinator(monkeypatch: pytest.MonkeyPatch, state: LightState) -> Any:
    module = _load_coordinator(monkeypatch)
    monkeypatch.setattr(module, "_SEGMENT_COALESCE_SECONDS", 0)
    coordinator = module.SurplifeCoordinator(FakeHass(), FakeEntry())
    coordinator.data = state
    coordinator.client = SimpleNamespace(segment_count=4, segments=None, animation=None)
    calls: list[tuple[Any, ...]] = []

    async def set_segments(colors: list[tuple[int, int, int]], brightness: int | None) -> None:
        calls.append(("segments", list(colors), brightness))
        coordinator.client.segments = tuple(colors)
        await asyncio.sleep(0)

    async def set_power(turn_on: bool) -> None:
        calls.append(("power", turn_on))

    coordinator.async_set_segments = set_segments
    coordinator.async_set_power = set_power
    return coordinator, calls


@pytest.mark.asyncio
async def test_segment_colors_follow_solid_color_and_white_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator, _calls = _segment_coordinator(
        monkeypatch, LightState(power=True, rgb=(255, 0, 0), brightness=255, white=0)
    )
    assert coordinator.segment_colors() == [(255, 0, 0)] * 4
    coordinator.data = LightState(power=True, rgb=(0, 60, 120), brightness=120, white=0)
    assert coordinator.segment_colors() == [(0, 128, 255)] * 4
    coordinator.data = LightState(power=True, rgb=(255, 0, 0), brightness=255, white=200)
    assert coordinator.segment_colors() is None
    coordinator.data = LightState(power=False, rgb=(255, 0, 0), brightness=255, white=0)
    assert coordinator.segment_colors() is None


@pytest.mark.asyncio
async def test_segment_burst_is_coalesced_into_one_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator, calls = _segment_coordinator(
        monkeypatch, LightState(power=True, rgb=(255, 0, 0), brightness=255, white=0)
    )
    await asyncio.gather(
        coordinator.async_set_segment_color(0, (0, 0, 255)),
        coordinator.async_set_segment_color(3, (0, 255, 0)),
    )
    assert calls == [
        ("segments", [(0, 0, 255), (255, 0, 0), (255, 0, 0), (0, 255, 0)], None)
    ]
    await coordinator.async_set_segment_color(1, (9, 9, 9))
    assert calls[-1] == (
        "segments",
        [(0, 0, 255), (9, 9, 9), (255, 0, 0), (0, 255, 0)],
        None,
    )


@pytest.mark.asyncio
async def test_turning_off_every_segment_turns_the_lamp_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator, calls = _segment_coordinator(
        monkeypatch, LightState(power=True, rgb=(255, 0, 0), brightness=255, white=0)
    )
    coordinator.client.segments = ((0, 0, 0), (0, 0, 0), (5, 5, 5), (0, 0, 0))
    await coordinator.async_set_segment_color(2, (0, 0, 0))
    assert calls == [("power", False)]


@pytest.mark.asyncio
async def test_segment_index_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    coordinator, _calls = _segment_coordinator(
        monkeypatch, LightState(power=True, rgb=(255, 0, 0), brightness=255, white=0)
    )
    with pytest.raises(ValueError):
        await coordinator.async_set_segment_color(4, (1, 1, 1))


@pytest.mark.asyncio
async def test_set_segments_powers_on_an_off_lamp_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), FakeEntry())
    coordinator.data = LightState(power=False, rgb=(255, 0, 0), brightness=255, white=0)
    order: list[str] = []

    async def set_power(_turn_on: bool) -> None:
        order.append("power")

    async def command(method: str, *_args: Any, **_kwargs: Any) -> None:
        order.append(method)

    coordinator.async_set_power = set_power
    coordinator._async_command = command
    await coordinator.async_set_preset("Rainbow")
    assert order == ["power", "set_segments"]


class OnDemandEntry(FakeEntry):
    title = "Test light"
    data = {"address": "DEVICE"}

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self.options = options or {}


@pytest.mark.asyncio
async def test_on_demand_defaults_and_idle_disconnect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), OnDemandEntry())
    assert coordinator.on_demand is True
    assert coordinator.keep_connected is False
    assert coordinator.disconnect_delay == 30
    assert coordinator.idle_poll_minutes == 5
    assert coordinator.update_interval == timedelta(minutes=5)

    coordinator._ble_device = object()
    client = UnreachableFakeClient()
    client.hang_attempts = 0
    coordinator.client = client
    coordinator._disconnect_delay = 0.05  # type: ignore[assignment]

    await coordinator._async_command("set_power", True)
    assert client.connected is True
    assert coordinator._disconnect_timer is not None

    await asyncio.sleep(0.1)
    assert client.connected is False
    assert coordinator._disconnect_timer is None


@pytest.mark.asyncio
async def test_second_command_resets_idle_timer_and_reuses_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), OnDemandEntry())
    coordinator._ble_device = object()
    client = UnreachableFakeClient()
    client.hang_attempts = 0
    coordinator.client = client
    coordinator._disconnect_delay = 0.08  # type: ignore[assignment]

    await coordinator._async_command("set_power", True)
    first_timer = coordinator._disconnect_timer
    assert client.connects == 1

    await asyncio.sleep(0.04)
    assert client.connected is True
    await coordinator._async_command("set_power", False)
    assert client.connects == 1
    assert coordinator._disconnect_timer is not first_timer
    assert first_timer is not None and first_timer.cancelled()

    await asyncio.sleep(0.05)
    assert client.connected is True

    await asyncio.sleep(0.06)
    assert client.connected is False


@pytest.mark.asyncio
async def test_zero_disconnect_delay_uses_persistent_polling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(
        FakeHass(), OnDemandEntry({"disconnect_delay": 0})
    )
    assert coordinator.keep_connected is True
    assert coordinator.on_demand is False
    assert coordinator.update_interval == module.UPDATE_INTERVAL

    coordinator._ble_device = object()
    client = UnreachableFakeClient()
    client.hang_attempts = 0
    coordinator.client = client

    await coordinator._async_command("set_power", True)
    assert client.connected is True
    assert coordinator._disconnect_timer is None


@pytest.mark.asyncio
async def test_dynamic_disconnect_delay_update(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), OnDemandEntry())
    client = UnreachableFakeClient()
    client.connected = True
    coordinator.client = client

    refreshes = 0

    async def refresh() -> None:
        nonlocal refreshes
        refreshes += 1

    coordinator.async_request_refresh = refresh
    coordinator._schedule_disconnect()
    assert coordinator._disconnect_timer is not None

    await coordinator.async_apply_options(0, 5)
    assert coordinator.keep_connected is True
    assert coordinator.update_interval == module.UPDATE_INTERVAL
    assert coordinator._disconnect_timer is None
    assert refreshes == 1

    await coordinator.async_apply_options(15, 10)
    assert coordinator.on_demand is True
    assert coordinator.update_interval == timedelta(minutes=10)
    assert coordinator._disconnect_timer is not None

    await coordinator.async_apply_options(15, 0)
    assert coordinator.update_interval is None
    await coordinator.async_disconnect()


@pytest.mark.asyncio
async def test_changed_idle_poll_replaces_the_scheduled_refresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), OnDemandEntry())
    # No entity is listening yet, so nothing gets scheduled.
    await coordinator.async_apply_options(30, 1)
    assert coordinator.scheduled is None

    coordinator._listeners[1] = object()
    coordinator.scheduled = timedelta(minutes=5)
    await coordinator.async_apply_options(30, 1)
    assert coordinator.scheduled == timedelta(minutes=1)
    # Turning the idle poll off cancels the refresh that was waiting.
    await coordinator.async_apply_options(30, 0)
    assert coordinator.scheduled is None


def test_idle_poll_option_sets_on_demand_interval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    off = module.SurplifeCoordinator(FakeHass(), OnDemandEntry({"idle_poll_interval": 0}))
    assert off.on_demand and off.update_interval is None
    hourly = module.SurplifeCoordinator(
        FakeHass(), OnDemandEntry({"idle_poll_interval": 60})
    )
    assert hourly.update_interval == timedelta(minutes=60)
    # A persistent link keeps its fast poll whatever the idle poll says.
    persistent = module.SurplifeCoordinator(
        FakeHass(), OnDemandEntry({"disconnect_delay": 0, "idle_poll_interval": 60})
    )
    assert persistent.update_interval == module.UPDATE_INTERVAL


def test_ble_visibility_needs_a_connectable_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), OnDemandEntry())
    assert coordinator.is_ble_visible() is False

    # Only a passive scanner sees it: no way to connect, so not available.
    seen: dict[bool, object | None] = {True: None, False: object()}
    monkeypatch.setattr(
        module.bluetooth,
        "async_ble_device_from_address",
        lambda _hass, _addr, connectable: seen[connectable],
    )
    assert coordinator.is_ble_visible() is False
    assert coordinator.device_available is False

    seen[True] = object()
    assert coordinator.is_ble_visible() is True
    assert coordinator.device_available is True


def test_entities_update_when_device_appears_and_disappears(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), OnDemandEntry())

    coordinator.async_set_ble_device(object(), None)
    assert coordinator.listener_updates == 1
    coordinator.async_set_ble_device(object(), None)
    assert coordinator.listener_updates == 1

    coordinator.async_mark_unavailable()
    assert coordinator.listener_updates == 2
    coordinator.async_set_ble_device(object(), None)
    assert coordinator.listener_updates == 3


def test_on_demand_availability_follows_failed_polls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    monkeypatch.setattr(
        module.bluetooth, "async_ble_device_from_address", lambda *_args: object()
    )
    coordinator = module.SurplifeCoordinator(FakeHass(), OnDemandEntry())
    # A first poll that failed leaves no state; stay available so a command or
    # the next idle poll can fill it in.
    coordinator.last_update_success = False
    assert coordinator.device_available is True
    # Polls that keep failing once there is state make it unavailable.
    coordinator.data = LightState(power=True)
    assert coordinator.device_available is False
    coordinator.last_update_success = True
    assert coordinator.device_available is True

    persistent = module.SurplifeCoordinator(
        FakeHass(), OnDemandEntry({"disconnect_delay": 0})
    )
    persistent.last_update_success = False
    assert persistent.device_available is False


@pytest.mark.asyncio
async def test_assumed_deadline_does_not_reconnect_when_idle_disconnected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), OnDemandEntry())
    coordinator.data = LightState(
        power=True, rgb=(255, 0, 0), brightness=255, white=0, assumed=True
    )
    coordinator._assumed_rgb = (255, 0, 0)
    coordinator._assumed_rgb_brightness = 255
    deadline = asyncio.get_running_loop().time()
    coordinator._assumed_rgb_deadline = deadline

    refreshes = 0

    async def refresh() -> None:
        nonlocal refreshes
        refreshes += 1

    coordinator.async_request_refresh = refresh
    await coordinator._refresh_after_assumed_deadline(deadline)
    assert refreshes == 0
    assert coordinator._assumed_rgb is None
    # Nothing confirmed the color, so it stays marked assumed.
    assert coordinator.data.assumed is True


@pytest.mark.asyncio
async def test_async_disconnect_cancels_pending_timer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_coordinator(monkeypatch)
    coordinator = module.SurplifeCoordinator(FakeHass(), OnDemandEntry())
    client = UnreachableFakeClient()
    client.connected = True
    coordinator.client = client

    coordinator._schedule_disconnect()
    timer = coordinator._disconnect_timer
    assert timer is not None

    await coordinator.async_disconnect()
    assert timer.cancelled()
    assert coordinator._disconnect_timer is None
    assert client.connected is False
