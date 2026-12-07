"""Serializable models shared by the CLI and Home Assistant integration."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any


def utc_now_iso() -> str:
    """Return a stable UTC timestamp for capture files."""
    return datetime.now(UTC).isoformat()


@dataclass(slots=True)
class DeviceAdvertisement:
    """A platform-neutral BLE advertisement snapshot."""

    identifier: str
    name: str | None
    rssi: int
    local_name: str | None = None
    service_uuids: list[str] = field(default_factory=list)
    manufacturer_data: dict[int, str] = field(default_factory=dict)
    service_data: dict[str, str] = field(default_factory=dict)
    tx_power: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class GattCharacteristic:
    """A GATT characteristic and its relevant properties."""

    uuid: str
    handle: int
    properties: list[str]
    descriptors: list[str] = field(default_factory=list)


@dataclass(slots=True)
class GattService:
    """A GATT service snapshot."""

    uuid: str
    handle: int
    characteristics: list[GattCharacteristic] = field(default_factory=list)


@dataclass(slots=True)
class GattProfile:
    """All GATT services visible for one device."""

    device_id: str
    services: list[GattService] = field(default_factory=list)

    @property
    def writable(self) -> list[GattCharacteristic]:
        return [
            characteristic
            for service in self.services
            for characteristic in service.characteristics
            if {"write", "write-without-response"}.intersection(characteristic.properties)
        ]

    @property
    def notifiable(self) -> list[GattCharacteristic]:
        return [
            characteristic
            for service in self.services
            for characteristic in service.characteristics
            if {"notify", "indicate"}.intersection(characteristic.properties)
        ]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class TrafficRecord:
    """One sent, received, or diagnostic capture event."""

    device_id: str
    direction: str
    payload_hex: str
    characteristic: str | None = None
    framing: str | None = None
    note: str | None = None
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ProtocolResolution:
    """Result of classifying a repeatable state response."""

    frame_family: str
    codec: str
    confidence: float
    repeatable: bool = False
    transport: str | None = None
    model_num: int | None = None
    firmware_version: int | None = None
    capabilities: set[str] = field(default_factory=set)
    source_packet_hex: str = ""
    notes: list[str] = field(default_factory=list)
    product_id: int | None = None

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["capabilities"] = sorted(self.capabilities)
        return result


@dataclass(slots=True)
class LightState:
    """Normalized light state, with unknown fields represented by None."""

    power: bool | None = None
    rgb: tuple[int, int, int] | None = None
    brightness: int | None = None
    white: int | None = None
    model_num: int | None = None
    firmware_version: int | None = None
    led_count: int | None = None
    assumed: bool = False
    raw_hex: str = ""
    product_id: int | None = None
    # Per-segment colors last sent by this integration. The lamp reports only
    # one color, so these are remembered rather than read back.
    segments: tuple[tuple[int, int, int], ...] | None = None
    # Built-in animation model the lamp reports running (E1 01), if any.
    animation_model: int | None = None
    # Segment lamps: EA 81 byte 8 while a pixel drawing (E1 04) plays, if one does.
    pixel_mode: int | None = None
    # Segment lamps: what the EA 81 frame says the lamp shows: "color", "animation",
    # "white", "remote_color" (picked on the remote; the color isn't reported),
    # "pixels", "playlist" or "unknown" (a mode set by the app this integration
    # doesn't know).
    segment_mode: str | None = None
    # IOTBT curtain only: EA 81 byte 7 mode, the built-in effect ID in scene mode, the
    # DIY play mode, and the speed in scene or DIY mode.
    mode: int | None = None
    effect: int | None = None
    play_mode: int | None = None
    speed: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class StripProfile:
    """Addressable strip layout reported by ``get_symp_config_v2`` (63 12 21 F0)."""

    point_count: int
    segment_count: int
    ic_type: int
    color_order: int
    music_segment_count: int
    support_type: int
    raw_hex: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def rgb_chromaticity_matches(
    expected: tuple[int, int, int],
    actual: tuple[int, int, int],
    tolerance: int = 12,
) -> bool:
    """Compare RGB chromaticity without comparing brightness twice."""
    expected_max = max(expected)
    actual_max = max(actual)
    if expected_max == 0 or actual_max == 0:
        return expected_max == actual_max
    expected_normalized = tuple(round(channel * 255 / expected_max) for channel in expected)
    actual_normalized = tuple(round(channel * 255 / actual_max) for channel in actual)
    return all(
        abs(left - right) <= tolerance
        for left, right in zip(expected_normalized, actual_normalized, strict=True)
    )


def rgb_state_matches(
    state: LightState,
    rgb: tuple[int, int, int],
    brightness: int,
    brightness_tolerance: int = 16,
) -> bool:
    """Return true when a reported RGB state matches a command."""
    return bool(
        state.rgb is not None
        and state.brightness is not None
        and state.white == 0
        and rgb_chromaticity_matches(rgb, state.rgb)
        and abs(brightness - state.brightness) <= brightness_tolerance
    )


def apply_assumed_rgb(
    state: LightState,
    rgb: tuple[int, int, int] | None,
    brightness: int | None,
) -> LightState:
    """Apply locally assumed RGB data to a polled device state."""
    if rgb is None:
        state.assumed = False
        return state
    state.rgb = rgb
    state.brightness = brightness
    state.white = 0
    state.assumed = True
    return state
