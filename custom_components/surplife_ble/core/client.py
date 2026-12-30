"""Async BLE client with guarded probe, control, raw-write, and replay paths."""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from dataclasses import replace
from typing import Any, Protocol, cast

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from . import curtain_c2
from .animations import AnimationCommand
from .calibration import IDENTITY, ColorCalibration
from .capture import JsonlCapture
from .framing import NotificationReassembler, SequenceCounter, segment_magichome
from .models import (
    GattCharacteristic,
    GattProfile,
    GattService,
    LightState,
    ProtocolResolution,
    StripProfile,
    TrafficRecord,
    rgb_state_matches,
)
from .pixels import PixelCommand, stretch
from .products import curtain_grid_size as product_curtain_grid_size
from .products import curtain_ram_product
from .protocol import (
    CURTAIN_C2_CODEC,
    IOTBT_COMMAND_FAMILY,
    IOTBT_PIXEL_POINTS,
    IOTBT_SEGMENT_COUNT,
    NO_COLOR_SWAP,
    SYMPHONY_CONFIG_QUERY,
    ProbeFrame,
    byte_to_percent,
    classic_power,
    classic_rgb,
    classic_white,
    classify_packet,
    experimental_e122_fill,
    extended_e0_rgb,
    extended_e0_white,
    extended_zone_power_off,
    frame_for_transport,
    iotbt_3b_hsv,
    iotbt_3b_white,
    iotbt_e1_animation,
    iotbt_e1_pixels,
    iotbt_e1_playlist,
    iotbt_e1_segment_rgb,
    iotbt_e1_segments,
    iotbt_power,
    iotbt_zone_power,
    original_power,
    parse_state,
    parse_symphony_config,
    probe_frames,
)
from .star_shows import SHOW_COMMAND_FAMILY, STAR_PRODUCT_ID, show_command, show_effect

_LOGGER = logging.getLogger(__name__)

ClientFactory = Callable[[BLEDevice], Any | Awaitable[Any]]

# ATT header bytes subtracted from the negotiated MTU to get a write's payload.
_ATT_HEADER_LENGTH = 3
# The default ATT MTU. A client reporting this (or nothing) has not told us the
# negotiated value, so long commands are sent as one write, as before.
_DEFAULT_ATT_MTU = 23
# Power command forms for IOTBT lamps, tried in order until one is confirmed.
POWER_FORM_APP = "switch_led_v3"
POWER_FORM_ZONE = "zone"
# The curtain upload was verified with 182-byte frames (ATT MTU - 4, as the app does).
CURTAIN_MAX_FRAME = 182


class BleakClientLike(Protocol):
    is_connected: bool
    services: Any

    async def connect(self) -> bool: ...
    async def disconnect(self) -> bool: ...
    async def start_notify(self, char_specifier: Any, callback: Callable[..., Any]) -> None: ...
    async def stop_notify(self, char_specifier: Any) -> None: ...
    async def write_gatt_char(
        self, char_specifier: Any, data: bytes, response: bool | None = None
    ) -> None: ...
    async def read_gatt_char(self, char_specifier: Any) -> bytearray: ...


def _uuid_is(uuid: str, short: str) -> bool:
    compact = uuid.lower().replace("-", "")
    return compact == short.lower() or compact.startswith(f"0000{short.lower()}")


class ControlLocked(RuntimeError):
    """The light's state frame isn't recognized, so commands aren't sent."""


class LightClient:
    """One BLE light connection and its resolved transport/protocol state."""

    def __init__(
        self,
        device: BLEDevice,
        advertisement: AdvertisementData | None = None,
        *,
        capture_path: str | None = None,
        client_factory: ClientFactory | None = None,
    ) -> None:
        self.device = device
        self.advertisement = advertisement
        self.capture = JsonlCapture(capture_path)
        self._client_factory = client_factory or BleakClient
        self._client: BleakClientLike | None = None
        self._profile: GattProfile | None = None
        self._notifications: asyncio.Queue[tuple[str, bytes]] = asyncio.Queue()
        self._reassemblers: dict[str, NotificationReassembler] = {}
        self._notifying: set[str] = set()
        # Characteristics whose subscription failed on this connection. They are
        # not retried until the next connection, so a broken one does not add a
        # slow GATT round trip before every write.
        self._notify_failed: set[str] = set()
        self._sequence = SequenceCounter()
        self._write_characteristic: GattCharacteristic | None = None
        self._probe_frame: ProbeFrame | None = None
        self.resolution: ProtocolResolution | None = None
        self.state: LightState | None = None
        self.strip_profile: StripProfile | None = None
        # The IOTBT power form confirmed to work on this lamp, once known.
        self._power_form: str | None = None
        # Per-segment colors last sent, kept across state refreshes.
        self._segments: tuple[tuple[int, int, int], ...] | None = None
        self._animation: AnimationCommand | None = None
        # The IOTBT star show last played (star_shows), or None after a color.
        self.star_show: str | None = None
        self._pixels: PixelCommand | None = None
        # IOTBT curtain only: the device never reports color or brightness, so the last
        # color sent is remembered here as assumed state.
        self._curtain_rgb: tuple[int, int, int] | None = None
        self._curtain_percent: int | None = None
        # Color calibration for curtain colors and uploads (identity: no change).
        self.curtain_calibration: ColorCalibration = IDENTITY
        # The light's channel swap, for lights wired GRB (or with green/blue or
        # red/blue swapped) whose controller assumes RGB. Per light, like the
        # curtain calibration above.
        self.color_swap: str = NO_COLOR_SWAP
        # Called with every complete notification packet, so a caller can pick up
        # state the lamp sends on its own (a remote, the app, a power cycle).
        self.packet_listener: Callable[[bytes], None] | None = None

    @property
    def connected(self) -> bool:
        return bool(self._client and self._client.is_connected)

    @property
    def resolved(self) -> bool:
        """True once a state query path has been found (it survives reconnects)."""
        return self._probe_frame is not None

    async def clear_cache(self) -> None:
        """Drop the cached GATT services, when the client supports a cache."""
        clear = getattr(self._client, "clear_cache", None)
        if clear is None:
            return
        with suppress(Exception):
            result = clear()
            if inspect.isawaitable(result):
                await result

    def set_ble_device(
        self,
        device: BLEDevice,
        advertisement: AdvertisementData | None = None,
    ) -> None:
        """Refresh the platform BLE object while preserving protocol resolution."""
        self.device = device
        self.advertisement = advertisement

    async def connect(self) -> None:
        if self.connected:
            return
        self.mark_disconnected()
        created = self._client_factory(self.device)
        client = cast(
            BleakClientLike, await created if inspect.isawaitable(created) else created
        )
        self._client = client
        if not client.is_connected:
            await client.connect()
        self._profile = self._build_profile()
        self._write_characteristic = self._choose_write_characteristic(self._profile)
        await self.acquire_mtu()

    def mark_disconnected(self, client: Any | None = None) -> None:
        """Clear state that belongs to the previous BLE connection."""
        if client is not None and client is not self._client:
            return
        self._notifying.clear()
        self._notify_failed.clear()
        self._flush_notifications()

    async def disconnect(self) -> None:
        if self._client is None:
            return
        for uuid in tuple(self._notifying):
            with suppress(Exception):
                await self._client.stop_notify(uuid)
        self.mark_disconnected()
        if self._client.is_connected:
            await self._client.disconnect()

    async def __aenter__(self) -> LightClient:
        await self.connect()
        return self

    async def __aexit__(self, *_args: object) -> None:
        await self.disconnect()

    def _require_client(self) -> BleakClientLike:
        if self._client is None or not self._client.is_connected:
            raise ConnectionError("BLE client is not connected")
        return self._client

    def _build_profile(self) -> GattProfile:
        client = self._require_client()
        services: list[GattService] = []
        for service in client.services:
            characteristics: list[GattCharacteristic] = []
            for characteristic in service.characteristics:
                descriptors = [
                    str(descriptor.uuid).lower() for descriptor in characteristic.descriptors
                ]
                characteristics.append(
                    GattCharacteristic(
                        uuid=str(characteristic.uuid).lower(),
                        handle=int(characteristic.handle),
                        properties=sorted(str(value) for value in characteristic.properties),
                        descriptors=descriptors,
                    )
                )
            services.append(
                GattService(
                    uuid=str(service.uuid).lower(),
                    handle=int(service.handle),
                    characteristics=characteristics,
                )
            )
        return GattProfile(device_id=self.device.address, services=services)

    async def inspect_gatt(self) -> GattProfile:
        if not self.connected:
            await self.connect()
        assert self._profile is not None
        return self._profile

    @staticmethod
    def _choose_write_characteristic(profile: GattProfile) -> GattCharacteristic | None:
        writable = profile.writable
        return next((item for item in writable if _uuid_is(item.uuid, "ff01")), None) or (
            writable[0] if writable else None
        )

    async def _start_notifications(self, only: str | None = None) -> None:
        client = self._require_client()
        assert self._profile is not None
        # The lamps answer on FF02. Subscribing to every notifiable characteristic
        # (Service Changed, vendor or OTA characteristics) adds GATT traffic and
        # can upset the firmware, so only fall back to all of them when FF02 is absent.
        notifiable = self._profile.notifiable
        preferred = [item for item in notifiable if _uuid_is(item.uuid, "ff02")]
        ordered = preferred or sorted(notifiable, key=lambda item: item.uuid)
        for characteristic in ordered:
            if characteristic.uuid in self._notifying or characteristic.uuid in self._notify_failed:
                continue
            if only is not None and not _uuid_is(characteristic.uuid, only):
                continue

            def callback(sender: Any, data: bytearray, *, uuid: str = characteristic.uuid) -> None:
                sender_uuid = str(getattr(sender, "uuid", uuid)).lower()
                payload = bytes(data)
                self.capture.write(
                    TrafficRecord(
                        device_id=self.device.address,
                        direction="rx",
                        payload_hex=payload.hex(),
                        characteristic=sender_uuid,
                        note="notification",
                    )
                )
                reassembler = self._reassemblers.setdefault(sender_uuid, NotificationReassembler())
                complete = reassembler.feed(payload)
                if complete:
                    for packet in complete:
                        self._notifications.put_nowait((sender_uuid, packet))
                        if self.packet_listener is not None:
                            self.packet_listener(packet)

            try:
                await client.start_notify(characteristic.uuid, callback)
            except Exception as err:
                self.capture.write(
                    TrafficRecord(
                        device_id=self.device.address,
                        direction="diagnostic",
                        payload_hex="",
                        characteristic=characteristic.uuid,
                        note=f"start_notify failed: {err}",
                    )
                )
                self._notify_failed.add(characteristic.uuid)
                continue
            self._notifying.add(characteristic.uuid)

    def _flush_notifications(self) -> None:
        while not self._notifications.empty():
            with suppress(asyncio.QueueEmpty):
                self._notifications.get_nowait()
        for reassembler in self._reassemblers.values():
            reassembler.reset()

    async def _write(
        self,
        payload: bytes,
        *,
        characteristic: GattCharacteristic | None = None,
        framing: str | None = None,
        note: str | None = None,
        prefer_response: bool = False,
    ) -> None:
        client = self._require_client()
        target = characteristic or self._write_characteristic
        if target is None:
            raise RuntimeError("device exposes no writable GATT characteristic")
        if prefer_response and "write" in target.properties:
            response = True
        else:
            response = (
                "write-without-response" not in target.properties
                and "write" in target.properties
            )
        await client.write_gatt_char(target.uuid, payload, response=response)
        self.capture.write(
            TrafficRecord(
                device_id=self.device.address,
                direction="tx",
                payload_hex=payload.hex(),
                characteristic=target.uuid,
                framing=framing,
                note=note,
            )
        )

    async def _send_inner(
        self,
        payload: bytes,
        transport: str,
        *,
        note: str,
        characteristic: GattCharacteristic | None = None,
        command_family: int = 0x0A,
    ) -> None:
        await self._start_notifications()
        sequence = self._sequence.next()
        max_frame = self._max_frame_length()
        if transport == "magichome2" and (max_frame is not None or len(payload) >= 255):
            frames = segment_magichome(
                payload,
                sequence,
                command_family=command_family,
                max_frame_length=max_frame or 255,
            )
        else:
            frames = [
                frame_for_transport(
                    payload,
                    transport,
                    sequence,
                    command_family=command_family,
                )
            ]
        segmented = len(frames) > 1
        for index, framed in enumerate(frames):
            await self._write(
                framed,
                characteristic=characteristic,
                framing=transport if not segmented else f"{transport}:segment-{index}",
                note=note,
                # Like the app, wait for each segment to be acknowledged at the
                # GATT level before sending the next one.
                prefer_response=segmented,
            )

    # ------------------------------------------------------------------
    # Raw-frame helpers for the `ble-rgb curtain` test commands. They skip
    # protocol resolution on purpose and only ever touch FF01 / FF02.
    # ------------------------------------------------------------------

    async def acquire_mtu(self) -> int | None:
        """Acquire the ATT MTU on BlueZ (bleak reports 23 until this is awaited).

        Returns the MTU if the backend reports one. Other backends have no
        ``_acquire_mtu`` and are left alone.
        """
        client = self._require_client()
        acquire = getattr(getattr(client, "_backend", None), "_acquire_mtu", None)
        if acquire is not None:
            with suppress(Exception):
                await acquire()
        mtu = getattr(client, "mtu_size", None)
        return int(mtu) if isinstance(mtu, int) else None

    async def subscribe_ff02(self) -> None:
        """Subscribe to FF02 only. Call before writing so no reply is missed."""
        if not self.connected:
            await self.connect()
        await self._start_notifications(only="ff02")
        if not any(_uuid_is(uuid, "ff02") for uuid in self._notifying):
            raise RuntimeError("device exposes no FF02 notify characteristic")

    def _ff01(self) -> GattCharacteristic:
        assert self._profile is not None
        target = next(
            (item for item in self._profile.writable if _uuid_is(item.uuid, "ff01")), None
        )
        if target is None:
            raise RuntimeError("device exposes no writable FF01 characteristic")
        return target

    async def send_frames(
        self,
        frames: list[bytes],
        *,
        note: str,
        gap: float = 0.02,
        prefer_response: bool | None = None,
    ) -> None:
        """Write already-framed bytes to FF01 (never to the OTA FF11 channel)."""
        if not self.connected:
            await self.connect()
        target = self._ff01()
        segmented = len(frames) > 1
        use_response = segmented if prefer_response is None else prefer_response
        for index, frame in enumerate(frames):
            await self._write(
                frame,
                characteristic=target,
                framing="magichome2" if not segmented else f"magichome2:segment-{index}",
                note=f"{note} [{index + 1}/{len(frames)}]",
                prefer_response=use_response,
            )
            if gap and index + 1 < len(frames):
                await asyncio.sleep(gap)

    def next_sequence(self) -> int:
        return self._sequence.next()

    def flush_notifications(self) -> None:
        self._flush_notifications()

    async def wait_notification(self, wait_seconds: float) -> bytes | None:
        """Return the next complete notification packet, or None after ``wait_seconds``."""
        try:
            _uuid, packet = await asyncio.wait_for(
                self._notifications.get(), timeout=wait_seconds
            )
        except TimeoutError:
            return None
        return packet

    def _max_frame_length(self) -> int | None:
        """Largest single write, or None when the negotiated MTU is unknown."""
        mtu = getattr(self._client, "mtu_size", None)
        if not isinstance(mtu, int) or mtu <= _DEFAULT_ATT_MTU:
            return None
        # The app caps v0 frames at 255 bytes.
        return min(mtu - _ATT_HEADER_LENGTH, 255)

    async def _read_candidates(self) -> list[tuple[str, bytes]]:
        client = self._require_client()
        assert self._profile is not None
        packets: list[tuple[str, bytes]] = []
        for service in self._profile.services:
            for characteristic in service.characteristics:
                if "read" not in characteristic.properties:
                    continue
                with suppress(Exception):
                    data = bytes(await client.read_gatt_char(characteristic.uuid))
                    if data:
                        packets.append((characteristic.uuid, data))
                        self.capture.write(
                            TrafficRecord(
                                device_id=self.device.address,
                                direction="rx",
                                payload_hex=data.hex(),
                                characteristic=characteristic.uuid,
                                note="read fallback",
                            )
                        )
        return packets

    async def _await_classification(
        self,
        wait_seconds: float,
        *,
        allow_reads: bool = True,
    ) -> tuple[ProtocolResolution, LightState | None] | None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait_seconds
        while (remaining := deadline - loop.time()) > 0:
            try:
                _characteristic, packet = await asyncio.wait_for(
                    self._notifications.get(), timeout=remaining
                )
            except TimeoutError:
                break
            classified = classify_packet(packet)
            if classified:
                resolution, _inner, framing = classified
                resolution.notes.append(f"Response interpretation: {framing}")
                return resolution, parse_state(packet, self.color_swap)
        if allow_reads:
            for _characteristic, packet in await self._read_candidates():
                classified = classify_packet(packet)
                if classified:
                    resolution, _inner, framing = classified
                    resolution.notes.append(f"Read interpretation: {framing}")
                    return resolution, parse_state(packet, self.color_swap)
        return None

    async def probe(
        self,
        *,
        allow_writes: bool,
        response_timeout: float = 1.25,
        exhaustive: bool = False,
    ) -> ProtocolResolution | None:
        """Send known state queries and require a repeatable response for control.

        By default the queries go only to the FF01 write characteristic when the
        device has one, and readable characteristics are not polled after each
        unanswered query. Writing guessed frames to other characteristics can make
        these lamps drop the connection. ``exhaustive=True`` tries every writable
        characteristic with the read fallback, for investigating unknown devices.
        """
        if not allow_writes:
            raise PermissionError("probing requires allow_writes=True")
        if not self.connected:
            await self.connect()
        await self._start_notifications()
        best: tuple[ProtocolResolution, LightState | None, ProbeFrame] | None = None
        assert self._profile is not None
        write_targets = sorted(
            self._profile.writable,
            key=lambda item: (not _uuid_is(item.uuid, "ff01"), item.uuid),
        )
        preferred = [item for item in write_targets if _uuid_is(item.uuid, "ff01")]
        narrow = not exhaustive and bool(preferred)
        if narrow:
            write_targets = preferred
        allow_reads = not narrow
        for write_target in write_targets:
            for candidate in probe_frames():
                self._flush_notifications()
                try:
                    await self._send_inner(
                        candidate.payload,
                        candidate.transport,
                        note=candidate.name,
                        characteristic=write_target,
                    )
                except Exception as err:
                    self.capture.write(
                        TrafficRecord(
                            device_id=self.device.address,
                            direction="diagnostic",
                            payload_hex=candidate.payload.hex(),
                            characteristic=write_target.uuid,
                            framing=candidate.transport,
                            note=f"probe write failed: {err}",
                        )
                    )
                    continue
                first = await self._await_classification(
                    response_timeout, allow_reads=allow_reads
                )
                if first is None:
                    continue
                resolution, state = first
                resolution.notes.append(f"Probe candidate: {candidate.name}")
                resolution.notes.append(f"Write characteristic: {write_target.uuid}")
                best = (resolution, state, candidate)

                self._flush_notifications()
                await self._send_inner(
                    candidate.payload,
                    candidate.transport,
                    note=f"{candidate.name}:confirmation",
                    characteristic=write_target,
                )
                confirmation = await self._await_classification(
                    response_timeout, allow_reads=allow_reads
                )
                if confirmation:
                    confirmed_resolution, confirmed_state = confirmation
                    same_identity = (
                        confirmed_resolution.frame_family == resolution.frame_family
                        and confirmed_resolution.model_num == resolution.model_num
                    )
                    if same_identity:
                        resolution.repeatable = True
                        resolution.transport = candidate.transport
                        resolution.confidence = 1.0
                        resolution.notes.append(
                            "State response repeated with the same frame family/model."
                        )
                        self.resolution = resolution
                        self.state = confirmed_state or state
                        self._probe_frame = candidate
                        self._write_characteristic = write_target
                        self.capture.write(
                            {
                                "timestamp": TrafficRecord(
                                    self.device.address, "diagnostic", ""
                                ).timestamp,
                                "device_id": self.device.address,
                                "direction": "resolution",
                                **resolution.to_dict(),
                            }
                        )
                        return resolution
        if best:
            self.resolution, self.state, self._probe_frame = best
            self.resolution.transport = self._probe_frame.transport
            self.resolution.notes.append("A matching response was seen once but not confirmed.")
            return self.resolution
        return None

    async def query_state(
        self,
        *,
        response_timeout: float = 1.5,
        allow_reads: bool = True,
    ) -> LightState | None:
        """Refresh state with the resolved query path, probing when necessary."""
        if not self.connected:
            await self.connect()
        if self._probe_frame is None:
            await self.probe(allow_writes=True)
            return self.state
        await self._start_notifications()
        self._flush_notifications()
        await self._send_inner(
            self._probe_frame.payload,
            self._probe_frame.transport,
            note="state refresh",
        )
        result = await self._await_classification(
            response_timeout,
            allow_reads=allow_reads,
        )
        if result is None:
            return None
        resolution, state = result
        previous = self.resolution
        if previous is not None and not previous.repeatable:
            # The probe saw one reply but missed the confirming one. A matching
            # reply to the same query now is that confirmation; without it the
            # light would stay locked until the integration is reloaded.
            if (
                resolution.frame_family == previous.frame_family
                and resolution.model_num == previous.model_num
            ):
                previous.repeatable = True
                previous.confidence = 1.0
                previous.notes.append("State response repeated on a later refresh.")
        resolution.repeatable = bool(previous and previous.repeatable)
        resolution.transport = previous.transport if previous else None
        self.resolution = resolution
        self._reconcile_animation(state)
        self.state = state
        return state

    def accept_pushed_state(self, packet: bytes) -> LightState | None:
        """Take a state frame the lamp sent without being asked.

        Only frames of the codec already resolved on this connection count, so a
        command acknowledgement or a stray frame can't change the protocol.
        Returns the new state, or None when the packet isn't one.
        """
        if self.resolution is None or not self.resolution.repeatable:
            return None
        classified = classify_packet(packet)
        if classified is None or classified[0].codec != self.resolution.codec:
            return None
        state = parse_state(packet, self.color_swap)
        if state is None:
            return None
        self._reconcile_animation(state)
        self.state = state
        return state

    def _reconcile_animation(self, state: LightState | None) -> None:
        """Keep the remembered animation in step with what the lamp reports."""
        if state is None or state.raw_hex == "":
            return
        if self.star_show is not None and state.animation_model != show_effect(self.star_show):
            # The star left the show (the app or remote picked another, or a color).
            self.star_show = None
        if self._pixels is not None and state.pixel_mode is None:
            # The lamp left the drawing (an animation, white, a color, a remote mode).
            self._pixels = None
        if self._animation is None:
            return
        if state.animation_model != self._animation.model:
            # The lamp left the animation (another app, a remote, a power cycle).
            self._animation = None
            self._pixels = None
            return
        # The lamp reports the first color's value, not the animation
        # brightness, so keep the commanded brightness.
        state.brightness = round(self._animation.brightness * 255 / 100)

    async def query_raw_state(self) -> bytes | None:
        """Query and return the raw state packet bytes, or None if no response."""
        state = await self.query_state()
        if state is not None and state.raw_hex:
            return bytes.fromhex(state.raw_hex)
        return None

    def _require_control_resolution(self) -> tuple[ProtocolResolution, ProbeFrame]:
        if self.resolution is None or self._probe_frame is None or not self.resolution.repeatable:
            raise RuntimeError("control requires a repeatable state response from this connection")
        if self.resolution.codec == "unresolved-ea81":
            raise ControlLocked(
                "this light reported a state this integration doesn't recognize, so "
                "control is locked"
            )
        return self.resolution, self._probe_frame

    async def set_power(self, turn_on: bool) -> None:
        resolution, probe = self._require_control_resolution()
        if resolution.codec.startswith("classic"):
            await self._send_inner(classic_power(turn_on), probe.transport, note="power")
        elif resolution.codec == "original-ledenet":
            await self._send_inner(original_power(turn_on), probe.transport, note="power")
        elif resolution.codec == "iotbt-ea81":
            await self._set_iotbt_power(turn_on, probe)
            return
        elif resolution.codec == CURTAIN_C2_CODEC:
            await self._send_curtain(curtain_c2.power(turn_on), "curtain power")
        elif turn_on:
            brightness = (
                byte_to_percent(self.state.brightness)
                if self.state and self.state.brightness
                else 100
            )
            await self._send_inner(extended_e0_white(brightness), probe.transport, note="power on")
        else:
            for zone in (0x24, 0x23):
                await self._send_inner(
                    extended_zone_power_off(zone), probe.transport, note=f"power off zone {zone:#x}"
                )
                await asyncio.sleep(0.05)
        if self.state is None:
            self.state = LightState()
        self.state.power = turn_on
        self.state.assumed = True

    async def _set_iotbt_power(self, turn_on: bool, probe: ProbeFrame) -> None:
        """Send power and confirm it with a state query, retrying once.

        The app's switch_led_v3 form is tried first (twice, to cover a dropped
        write), then the legacy zone form. A form is only cached when the lamp
        was confirmed in the opposite state beforehand, so a lamp that was
        already on cannot "confirm" a form it ignored.
        """
        prior = None
        if self.state is not None and not self.state.assumed:
            prior = self.state.power
        preferred = self._power_form or POWER_FORM_APP
        other = POWER_FORM_ZONE if preferred == POWER_FORM_APP else POWER_FORM_APP
        for form in (preferred, preferred, other):
            if form == POWER_FORM_ZONE:
                await self._send_inner(
                    iotbt_zone_power(turn_on), probe.transport, note="power zone"
                )
            else:
                await self._send_inner(
                    iotbt_power(turn_on),
                    probe.transport,
                    note="power switch_led_v3",
                    command_family=IOTBT_COMMAND_FAMILY,
                )
            confirmed = None
            # The first reply after a color write can be stale; ask twice
            # before treating the command as dropped.
            for delay in (0.15, 0.3):
                await asyncio.sleep(delay)
                confirmed = await self.query_state(response_timeout=0.75, allow_reads=False)
                if confirmed is not None and confirmed.power is turn_on:
                    break
            if confirmed is not None and confirmed.power is turn_on:
                if prior is not None and prior is not turn_on:
                    self._power_form = form
                return
            _LOGGER.debug("Power %s via %s not confirmed", "on" if turn_on else "off", form)
        self._mark_power(turn_on)

    def _mark_power(self, turn_on: bool) -> None:
        if self.state is None:
            self.state = LightState()
        self.state.power = turn_on
        self.state.assumed = True

    @property
    def segment_count(self) -> int:
        """Segments to address: the queried strip profile, else the lamp default."""
        if self.strip_profile is not None:
            return self.strip_profile.segment_count
        return IOTBT_SEGMENT_COUNT

    @property
    def segments(self) -> tuple[tuple[int, int, int], ...] | None:
        """Per-segment colors last sent, or None after a uniform color."""
        return self._segments

    async def query_strip_profile(self, *, response_timeout: float = 1.0) -> StripProfile | None:
        """Ask the lamp for its LED strip configuration (get_symp_config_v2)."""
        resolution, probe = self._require_control_resolution()
        if resolution.codec != "iotbt-ea81":
            return None
        loop = asyncio.get_running_loop()
        for family in (0x0A, IOTBT_COMMAND_FAMILY):
            self._flush_notifications()
            await self._send_inner(
                SYMPHONY_CONFIG_QUERY,
                probe.transport,
                note="strip profile query",
                command_family=family,
            )
            deadline = loop.time() + response_timeout
            while (remaining := deadline - loop.time()) > 0:
                try:
                    _characteristic, packet = await asyncio.wait_for(
                        self._notifications.get(), timeout=remaining
                    )
                except TimeoutError:
                    break
                profile = parse_symphony_config(packet)
                if profile is not None:
                    _LOGGER.debug("Strip profile reply (cmd %#04x): %s", family, packet.hex())
                    self.strip_profile = profile
                    return profile
                _LOGGER.debug(
                    "Unparsed reply to strip profile query (cmd %#04x): %s", family, packet.hex()
                )
        _LOGGER.debug("No strip profile reply; using %s segments", IOTBT_SEGMENT_COUNT)
        return None

    async def set_segments(
        self,
        colors: Sequence[tuple[int, int, int]],
        *,
        brightness: int = 100,
    ) -> None:
        """Paint each lamp segment its own color with one E1 03 command.

        A shorter color list is stretched evenly across the segments, so two
        colors give a half-and-half split.
        """
        resolution, probe = self._require_control_resolution()
        if resolution.codec != "iotbt-ea81":
            raise RuntimeError("per-segment color needs an IOTBT symphony lamp")
        if not colors:
            raise ValueError("at least one color is required")
        brightness = max(1, min(100, brightness))
        count = self.segment_count
        if len(colors) > count:
            raise ValueError(f"this lamp has {count} segments; got {len(colors)} colors")
        stretched = tuple(
            tuple(max(0, min(255, int(c))) for c in colors[i * len(colors) // count])
            for i in range(count)
        )
        self._flush_notifications()
        await self._send_inner(
            iotbt_e1_segments(stretched, brightness, swap=self.color_swap),
            probe.transport,
            note="set segments e1 03",
            command_family=IOTBT_COMMAND_FAMILY,
        )
        self._segments = stretched  # type: ignore[assignment]
        self._animation = None
        self._pixels = None
        self.state = LightState(
            power=True,
            rgb=stretched[0],  # type: ignore[arg-type]
            brightness=round(brightness * 255 / 100),
            white=0,
            model_num=resolution.model_num,
            firmware_version=resolution.firmware_version,
            product_id=resolution.product_id,
            segments=self._segments,
            assumed=True,
        )
        # The lamp needs a state round trip before it accepts the next long
        # segment write. Its first reply can still describe the previous
        # colors, so only a reply matching the first segment replaces the
        # commanded state.
        await self._confirm_rgb_state(stretched[0], round(brightness * 255 / 100))  # type: ignore[arg-type]
        if self.state is not None:
            self.state.segments = self._segments

    @property
    def animation(self) -> AnimationCommand | None:
        """The animation last sent, or None after a color or white command."""
        return self._animation

    async def set_animation(self, command: AnimationCommand) -> None:
        """Start one of the lamp's built-in animations with an E1 01 command."""
        resolution, probe = self._require_control_resolution()
        if resolution.codec != "iotbt-ea81":
            raise RuntimeError("animations need an IOTBT symphony lamp")
        brightness = max(1, min(100, command.brightness))
        command = replace(command, brightness=brightness)
        payload = iotbt_e1_animation(
            command.model,
            command.colors,
            background=command.background,
            brightness=brightness,
            speed=command.speed,
            density=command.density,
            direction=command.direction,
            model_expand=command.model_expand,
            hsv=command.hsv,
            swap=self.color_swap,
        )
        self._flush_notifications()
        await self._send_inner(
            payload,
            probe.transport,
            note=f"set animation e1 01 model {command.model}",
            command_family=IOTBT_COMMAND_FAMILY,
        )
        self._segments = None
        self._animation = None
        self._pixels = None
        commanded = LightState(
            power=True,
            animation_model=command.model,
            rgb=command.colors[0],
            brightness=round(brightness * 255 / 100),
            white=0,
            model_num=resolution.model_num,
            firmware_version=resolution.firmware_version,
            product_id=resolution.product_id,
            assumed=True,
        )
        self.state = commanded
        # Give the lamp the same state round trip as after a segment write, and
        # log what it reports while animating (not yet known).
        reply = await self.query_state(response_timeout=0.75, allow_reads=False)
        if reply is not None:
            _LOGGER.debug("State while animating model %s: %s", command.model, reply.raw_hex)
            if reply.power is not None:
                commanded.power = reply.power
            if reply.animation_model is not None and reply.animation_model != command.model:
                _LOGGER.debug(
                    "Lamp reports model %s after sending %s", reply.animation_model, command.model
                )
        self._animation = command
        self.state = commanded

    @property
    def point_count(self) -> int:
        """LED points to address in a pixel drawing: the strip profile, else the app's 29."""
        if self.strip_profile is not None and self.strip_profile.point_count:
            return min(self.strip_profile.point_count, 255)
        return IOTBT_PIXEL_POINTS

    @property
    def pixels(self) -> PixelCommand | None:
        """The pixel drawing last sent, or None after any other command."""
        return self._pixels

    def _require_symphony(self, what: str) -> ProbeFrame:
        resolution, probe = self._require_control_resolution()
        if resolution.codec != "iotbt-ea81":
            raise RuntimeError(f"{what} need an IOTBT symphony lamp")
        return probe

    def _commanded_state(self, rgb: tuple[int, int, int], brightness: int) -> LightState:
        resolution = self.resolution
        assert resolution is not None
        return LightState(
            power=True,
            rgb=rgb,
            brightness=round(brightness * 255 / 100),
            white=0,
            model_num=resolution.model_num,
            firmware_version=resolution.firmware_version,
            product_id=resolution.product_id,
            assumed=True,
        )

    async def set_pixels(self, command: PixelCommand) -> None:
        """Draw one color per LED point with an E1 04 frame (the app's Scribble)."""
        probe = self._require_symphony("pixel drawings")
        brightness = max(1, min(100, command.brightness))
        command = replace(command, brightness=brightness)
        points = stretch(command.colors, self.point_count)
        self._flush_notifications()
        await self._send_inner(
            iotbt_e1_pixels(
                points,
                mode=command.mode,
                direction=command.direction,
                density=command.density,
                speed=command.speed,
                brightness=brightness,
                swap=self.color_swap,
            ),
            probe.transport,
            note=f"set pixels e1 04 mode {command.mode}",
            command_family=IOTBT_COMMAND_FAMILY,
        )
        lit = next((rgb for rgb in points if any(rgb)), points[0])
        self._segments = None
        self._animation = None
        self.state = self._commanded_state(lit, brightness)
        reply = await self.query_state(response_timeout=0.75, allow_reads=False)
        if reply is not None:
            _LOGGER.debug("State while drawing pixels: %s", reply.raw_hex)
        self._pixels = command
        self.state = self._commanded_state(lit, brightness)

    async def play_playlist(self, steps: Sequence[tuple[AnimationCommand, int]]) -> None:
        """Have the lamp cycle through animations itself with an E1 02 playlist."""
        probe = self._require_symphony("playlists")
        encoded = []
        for command, seconds in steps:
            encoded.append(
                (
                    iotbt_e1_animation(
                        command.model,
                        command.colors,
                        background=command.background,
                        brightness=max(1, min(100, command.brightness)),
                        speed=command.speed,
                        density=command.density,
                        direction=command.direction,
                        model_expand=command.model_expand,
                        hsv=command.hsv,
                        swap=self.color_swap,
                    ),
                    seconds,
                )
            )
        payload = iotbt_e1_playlist(encoded)
        self._flush_notifications()
        await self._send_inner(
            payload,
            probe.transport,
            note=f"play playlist e1 02 ({len(steps)} steps)",
            command_family=IOTBT_COMMAND_FAMILY,
        )
        self._segments = None
        self._animation = None
        self._pixels = None
        first = steps[0][0]
        commanded = self._commanded_state(first.colors[0], max(1, min(100, first.brightness)))
        self.state = commanded
        reply = await self.query_state(response_timeout=0.75, allow_reads=False)
        if reply is not None:
            _LOGGER.debug("State while playing a playlist: %s", reply.raw_hex)
        self.state = commanded

    async def set_rgb(
        self,
        red: int,
        green: int,
        blue: int,
        *,
        brightness: int = 100,
        experimental_e122: bool = False,
    ) -> None:
        resolution, probe = self._require_control_resolution()
        brightness = max(1, min(100, brightness))
        if resolution.codec.startswith("classic"):
            scale = brightness / 100
            payload = classic_rgb(
                round(red * scale),
                round(green * scale),
                round(blue * scale),
                nine_byte=resolution.codec == "classic-9byte",
                swap=self.color_swap,
            )
            await self._send_inner(payload, probe.transport, note="set rgb")
        elif resolution.codec == CURTAIN_C2_CODEC:
            await self._set_curtain_rgb(red, green, blue, brightness)
            return
        elif resolution.codec == "iotbt-ea81":
            if resolution.product_id == STAR_PRODUCT_ID:
                payload = iotbt_3b_hsv(red, green, blue, brightness, swap=self.color_swap)
                note = "set rgb 3b a1"
                self.star_show = None
            else:
                payload = iotbt_e1_segment_rgb(
                    red,
                    green,
                    blue,
                    brightness,
                    segment_count=self.segment_count,
                    swap=self.color_swap,
                )
                note = "set rgb e1 03"
            expected_brightness = round(brightness * 255 / 100)
            self._segments = None
            self._animation = None
            self._pixels = None
            self._flush_notifications()
            await self._send_inner(
                payload,
                probe.transport,
                note=note,
                command_family=IOTBT_COMMAND_FAMILY,
            )
            self.state = LightState(
                power=True,
                rgb=(red, green, blue),
                brightness=expected_brightness,
                white=0,
                model_num=resolution.model_num,
                firmware_version=resolution.firmware_version,
                assumed=True,
            )
            await self._confirm_rgb_state((red, green, blue), expected_brightness)
            return
        elif experimental_e122:
            if "candidate-e122" not in resolution.capabilities:
                raise RuntimeError("E1 22 is only enabled for a matching extended candidate")
            scale = brightness / 100
            payload = experimental_e122_fill(
                round(red * scale),
                round(green * scale),
                round(blue * scale),
                swap=self.color_swap,
            )
            await self._send_inner(payload, probe.transport, note="set rgb")
        else:
            payload = extended_e0_rgb(red, green, blue, brightness, self.color_swap)
            await self._send_inner(payload, probe.transport, note="set rgb")
        self.state = LightState(
            power=True,
            rgb=(red, green, blue),
            brightness=round(brightness * 255 / 100),
            white=0,
            model_num=resolution.model_num,
            firmware_version=resolution.firmware_version,
            assumed=True,
        )

    async def _confirm_rgb_state(
        self,
        expected_rgb: tuple[int, int, int],
        expected_brightness: int,
    ) -> None:
        """Complete the state round trip required between segment writes."""
        optimistic = self.state
        result = await self._await_classification(0.15, allow_reads=False)
        if result is not None:
            resolution, confirmed = result
            resolution.repeatable = bool(self.resolution and self.resolution.repeatable)
            resolution.transport = self.resolution.transport if self.resolution else None
            self.resolution = resolution
            if confirmed is not None and rgb_state_matches(
                confirmed, expected_rgb, expected_brightness
            ):
                confirmed.assumed = False
                self.state = confirmed
                return
        for attempt in range(2):
            confirmed = await self.query_state(response_timeout=0.75, allow_reads=False)
            if confirmed is None:
                break
            if rgb_state_matches(confirmed, expected_rgb, expected_brightness):
                confirmed.assumed = False
                self.state = confirmed
                return
            if attempt == 0:
                await asyncio.sleep(0.15)
        self.state = optimistic

    def _star_plays_unknown_show(self) -> bool:
        return (
            self.resolution is not None
            and self.resolution.product_id == STAR_PRODUCT_ID
            and self.state is not None
            and self.state.animation_model is not None
        )

    async def play_star_show(self, name: str, brightness: int | None = None) -> None:
        """Play one of the IOTBT star's built-in shows (see ``star_shows``)."""
        resolution, probe = self._require_control_resolution()
        if resolution.product_id != STAR_PRODUCT_ID:
            raise RuntimeError("built-in shows are only known for the IOTBT star (product 2)")
        await self._send_inner(
            show_command(name, brightness),
            probe.transport,
            note=f"star show {name}",
            command_family=SHOW_COMMAND_FAMILY,
        )
        self.star_show = name
        self._segments = None
        self._animation = None
        self._pixels = None
        await asyncio.sleep(0.3)
        await self.query_state()

    async def set_white(
        self,
        brightness: int,
        *,
        experimental_e122: bool = False,
    ) -> None:
        resolution, probe = self._require_control_resolution()
        if resolution.codec == CURTAIN_C2_CODEC:
            raise RuntimeError("the IOTBT curtain is RGB-only and has no white channel")
        brightness = max(1, min(100, brightness))
        white_byte = round(brightness * 255 / 100)
        if resolution.codec.startswith("classic"):
            payload = classic_white(
                white_byte,
                nine_byte=resolution.codec == "classic-9byte",
            )
            await self._send_inner(payload, probe.transport, note="set white")
        elif resolution.codec == "iotbt-ea81" and resolution.product_id == STAR_PRODUCT_ID:
            # The star is RGB-only: 3B B1 leaves it dark, so white is saturation 0.
            await self.set_rgb(255, 255, 255, brightness=brightness)
            return
        elif resolution.codec == "iotbt-ea81":
            payload = iotbt_3b_white(brightness)
            self._segments = None
            self._animation = None
            self._pixels = None
            await self._send_inner(
                payload,
                probe.transport,
                note="set white",
                command_family=IOTBT_COMMAND_FAMILY,
            )
        elif experimental_e122:
            if "candidate-e122" not in resolution.capabilities:
                raise RuntimeError("E1 22 is only enabled for a matching extended candidate")
            payload = experimental_e122_fill(0, 0, 0, white=white_byte)
            await self._send_inner(payload, probe.transport, note="set white")
        else:
            payload = extended_e0_white(brightness)
            await self._send_inner(payload, probe.transport, note="set white")
        self.state = LightState(
            power=True,
            rgb=(0, 0, 0),
            brightness=white_byte,
            white=white_byte,
            model_num=resolution.model_num,
            firmware_version=resolution.firmware_version,
            assumed=True,
        )

    async def set_brightness(self, brightness: int) -> None:
        brightness = max(1, min(100, brightness))
        if self.resolution and self.resolution.codec == CURTAIN_C2_CODEC:
            await self._set_curtain_brightness(brightness)
            return
        if self.resolution and self.resolution.codec == "iotbt-ea81":
            # The 3B 01 standalone brightness command is not accepted by this
            # device. Re-send the current color or white command with the new
            # brightness, which is what the official app does.
            if self.star_show is not None:
                await self.play_star_show(self.star_show, brightness)
            elif self._star_plays_unknown_show():
                # A show started from the app: we don't have its bytes to re-send,
                # and a color would replace it.
                raise ValueError(
                    "the star is playing a show started outside Home Assistant; "
                    "pick a show here to change its brightness"
                )
            elif self._animation is not None:
                await self.set_animation(
                    replace(self._animation, brightness=brightness)
                )
            elif self.state and self.state.white:
                await self.set_white(brightness)
            elif self._pixels is not None:
                await self.set_pixels(replace(self._pixels, brightness=brightness))
            elif self._segments is not None:
                await self.set_segments(self._segments, brightness=brightness)
            else:
                rgb = self.state.rgb if self.state and self.state.rgb else (255, 255, 255)
                await self.set_rgb(*rgb, brightness=brightness)
            return
        if self.state and self.state.white:
            await self.set_white(brightness)
            return
        rgb = self.state.rgb if self.state and self.state.rgb else (255, 255, 255)
        await self.set_rgb(*rgb, brightness=brightness)

    async def raw_write(
        self,
        characteristic_uuid: str,
        payload: bytes,
        *,
        allow_raw_write: bool,
    ) -> None:
        if not allow_raw_write:
            raise PermissionError("raw writes require allow_raw_write=True")
        if not 1 <= len(payload) <= 512:
            raise ValueError("raw payload must contain 1 to 512 bytes")
        profile = await self.inspect_gatt()
        normalized_uuid = characteristic_uuid.casefold()
        target = next(
            (item for item in profile.writable if item.uuid.casefold() == normalized_uuid),
            None,
        )
        if target is None:
            raise ValueError("the selected characteristic is not writable")
        await self._write(payload, characteristic=target, framing="raw", note="explicit raw write")

    # ------------------------------------------------------------------
    # IOTBT curtain (product 0xC2). All frames go to FF01 as MagicHome2 transport frames.
    # ------------------------------------------------------------------

    @property
    def is_curtain(self) -> bool:
        return bool(self.resolution and self.resolution.codec == CURTAIN_C2_CODEC)

    @property
    def curtain_rgb(self) -> tuple[int, int, int] | None:
        """The last color sent, or None. The device never reports it (assumed state)."""
        return self._curtain_rgb

    @property
    def curtain_percent(self) -> int | None:
        """The last brightness percent sent, or None. The device never reports it."""
        return self._curtain_percent

    def _curtain_frames(self, payload: bytes, command_family: int) -> list[bytes]:
        """Frame a curtain command, split into segments like the app (at most 182 bytes)."""
        max_frame = min(self._max_frame_length() or CURTAIN_MAX_FRAME, CURTAIN_MAX_FRAME)
        return segment_magichome(
            payload,
            self._sequence.next(),
            command_family=command_family,
            max_frame_length=max_frame,
        )

    def _require_curtain(self) -> None:
        if not self.is_curtain:
            raise RuntimeError("this device is not a curtain light")
        if not self.resolution or not self.resolution.repeatable:
            raise RuntimeError("control requires a repeatable state response from this connection")

    async def _ensure_ff02(self) -> None:
        if not any(_uuid_is(uuid, "ff02") for uuid in self._notifying):
            await self._start_notifications(only="ff02")

    async def _send_curtain(self, command: curtain_c2.CurtainCommand, note: str) -> None:
        """Frame a verified curtain command (segmented if long) and write it to FF01."""
        await self._ensure_ff02()
        frames = self._curtain_frames(command.payload, command.cmd_id)
        await self.send_frames(frames, note=note)

    async def _curtain_ensure_on(self) -> None:
        """Send power on first if the last known state is off."""
        if self.state is not None and self.state.power is False:
            await self._send_curtain(curtain_c2.power(True), "curtain power on")
            await asyncio.sleep(0.15)

    async def _set_curtain_rgb(self, red: int, green: int, blue: int, brightness: int) -> None:
        command = curtain_c2.color_rgb(
            red, green, blue, brightness, calibration=self.curtain_calibration
        )
        await self._curtain_ensure_on()
        await self._send_curtain(command, "curtain color")
        self._curtain_rgb = (red, green, blue)
        self._curtain_percent = brightness
        self.state = LightState(
            power=True,
            rgb=(red, green, blue),
            brightness=round(brightness * 255 / 100),
            white=0,
            assumed=True,
            mode=curtain_c2.MODE_COLOR,
        )

    async def _set_curtain_brightness(self, brightness: int) -> None:
        """Brightness is part of every command: resend the active color, effect or animation."""
        state = self.state
        if state is not None and state.mode == curtain_c2.MODE_SCENE and state.effect:
            await self.set_effect(state.effect, state.speed or 50, brightness)
        elif state is not None and state.mode == curtain_c2.MODE_DIY:
            play_mode = state.play_mode
            if play_mode is None:
                play_mode = curtain_c2.DEFAULT_PLAY_MODE
            await self.play_animation(play_mode, state.speed or 50, brightness)
        else:
            red, green, blue = self._curtain_rgb or (255, 255, 255)
            await self._set_curtain_rgb(red, green, blue, brightness)

    async def set_effect(self, effect_id: int, speed: int = 50, brightness: int = 100) -> None:
        """Start a built-in curtain effect (``E0 02``). Effects 1 and 10 are verified."""
        self._require_curtain()
        speed = max(1, min(100, speed))
        brightness = max(1, min(100, brightness))
        command = curtain_c2.effect(effect_id, speed, brightness)
        await self._curtain_ensure_on()
        await self._send_curtain(command, "curtain effect")
        self._curtain_percent = brightness
        self.state = LightState(
            power=True,
            brightness=round(brightness * 255 / 100),
            assumed=True,
            mode=curtain_c2.MODE_SCENE,
            effect=effect_id,
            speed=speed,
        )

    async def play_animation(
        self,
        mode: int = curtain_c2.DEFAULT_PLAY_MODE,
        speed: int = 50,
        brightness: int = 100,
    ) -> None:
        """Play the uploaded animation (``E2 09``): mode 0 and 1 loop, 2 and up hold frame 1."""
        self._require_curtain()
        speed = max(1, min(100, speed))
        brightness = max(1, min(100, brightness))
        command = curtain_c2.play(mode, speed, brightness)
        await self._curtain_ensure_on()
        await self._send_curtain(command, "curtain play")
        self._curtain_percent = brightness
        self.state = LightState(
            power=True,
            brightness=round(brightness * 255 / 100),
            assumed=True,
            mode=curtain_c2.MODE_DIY,
            play_mode=mode,
            speed=speed,
        )

    async def upload_steps(
        self,
        steps: Sequence[curtain_c2.UploadStep],
        *,
        ack_timeout: float = 4.0,
        progress: Callable[[str], None] | None = None,
        step_retries: int = 2,
    ) -> None:
        """Send prepared upload steps (``EA 01``..``EA 04``) and check the device replies.

        This writes the animation to the device flash. It does not check the codec: the
        caller must know the device is an IOTBT curtain.

        An acked step is not followed by the next one until its reply arrives. For a
        content frame that is ``EA 03 <u16 index> <status>`` with the index of the frame
        just sent, so the device is never sent more than one frame at a time. Timed-out
        acked steps are retried up to ``step_retries`` times with a fresh sequence byte.
        Raises :class:`curtain_c2.CurtainUploadError` if an acked step still gets no
        matching reply within ``ack_timeout`` seconds or any reply has a non-zero status
        (status 2 means the upload is too big for the device).
        """
        if step_retries < 0:
            raise ValueError("step_retries cannot be negative")
        report = progress or (lambda _line: None)
        await self._ensure_ff02()
        self._flush_notifications()
        for step in steps:
            preview = step.payload[:16].hex() + ("..." if len(step.payload) > 16 else "")
            for attempt in range(step_retries + 1):
                segments = self._curtain_frames(step.payload, curtain_c2.CMD_UPLOAD)
                if attempt == 0:
                    report(
                        f"{step.name}: {len(step.payload)} B in {len(segments)} frame(s) {preview}"
                    )
                else:
                    report(
                        f"  retrying '{step.name}' ({attempt}/{step_retries}) "
                        f"after {ack_timeout:g}s"
                    )
                await self.send_frames(segments, note=f"curtain upload {step.name}")
                if not step.acked:
                    await self._drain_upload_replies(0.05, report)
                    break
                if await self._wait_upload_ack(step, ack_timeout, report):
                    break
            else:
                raise curtain_c2.CurtainUploadError(
                    f"no reply to upload step '{step.name}' within {ack_timeout:g}s"
                )

    @property
    def curtain_grid_size(self) -> tuple[int, int]:
        """Pixel matrix dimensions for this curtain (width, height)."""
        product_id = self.resolution.product_id if self.resolution is not None else None
        return product_curtain_grid_size(product_id)

    @property
    def curtain_uses_ram_upload(self) -> bool:
        """True when this curtain uploads animations via E2 07/08 RAM instead of EA flash."""
        product_id = self.resolution.product_id if self.resolution is not None else None
        return curtain_ram_product(product_id)

    async def upload_frames(
        self,
        frames: list[list[tuple[int, int, int]]],
        *,
        ack_timeout: float = 4.0,
        progress: Callable[[str], None] | None = None,
        steps: Sequence[curtain_c2.UploadStep] | None = None,
        step_retries: int = 2,
    ) -> None:
        """Upload buffer-order frames to the device flash.

        The color calibration of this client is applied to every pixel.
        """
        if steps is None:
            width, height = self.curtain_grid_size
            builder = (
                curtain_c2.build_ram_upload
                if self.curtain_uses_ram_upload
                else curtain_c2.build_upload
            )
            steps = builder(
                frames, self.curtain_calibration, width=width, height=height
            )
        await self.upload_steps(
            steps,
            ack_timeout=ack_timeout,
            progress=progress,
            step_retries=step_retries,
        )

    async def upload_curtain_animation(
        self,
        frames: list[list[tuple[int, int, int]]],
        *,
        mode: int = curtain_c2.DEFAULT_PLAY_MODE,
        speed: int = 50,
        brightness: int = 100,
        ack_timeout: float = 4.0,
        steps: Sequence[curtain_c2.UploadStep] | None = None,
        step_retries: int = 2,
    ) -> None:
        """Upload frames to flash, then play them. For a resolved curtain only."""
        self._require_curtain()
        await self.upload_frames(
            frames,
            ack_timeout=ack_timeout,
            steps=steps,
            step_retries=step_retries,
        )
        await self.play_animation(mode, speed, brightness)

    async def _drain_upload_replies(
        self, wait_seconds: float, report: Callable[[str], None]
    ) -> None:
        while (packet := await self.wait_notification(wait_seconds)) is not None:
            reply = curtain_c2.parse_upload_reply(packet)
            if reply is not None:
                curtain_c2.check_upload_reply(reply)
                report(f"  reply: EA {reply.step:02x} status {reply.status:#04x}")

    async def _wait_upload_ack(
        self,
        step: curtain_c2.UploadStep,
        wait_seconds: float,
        report: Callable[[str], None],
    ) -> bool:
        """Wait for the reply to ``step``: ``EA <step> <status>``, or ``EA 03 <index> <status>``.

        A reply for another content frame does not count as the ack: it is logged and the
        wait continues until the deadline. A non-zero status in any reply is an error.
        Returns True when the expected reply arrives, False on timeout.
        """
        expected = step.payload[1]
        expected_index = int.from_bytes(step.payload[2:4], "big") if expected == 3 else None
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait_seconds
        while (remaining := deadline - loop.time()) > 0:
            packet = await self.wait_notification(remaining)
            if packet is None:
                break
            reply = curtain_c2.parse_upload_reply(packet)
            if reply is None:
                continue
            curtain_c2.check_upload_reply(reply)
            if reply.step == expected and reply.index == expected_index:
                report(f"  reply: EA {reply.step:02x} status {reply.status:#04x}")
                return True
            report(
                f"  ignoring reply EA {reply.step:02x}"
                + (f" for frame {reply.index}" if reply.index is not None else "")
                + f" while waiting for '{step.name}'"
            )
        return False


    async def replay(
        self,
        records: list[TrafficRecord],
        *,
        allow_raw_write: bool,
        delay: float = 0.05,
    ) -> None:
        """Replay reviewed TX records through their exact characteristics."""
        if not allow_raw_write:
            raise PermissionError("replay requires allow_raw_write=True")
        if delay < 0:
            raise ValueError("replay delay cannot be negative")
        profile = await self.inspect_gatt()
        writable_uuids = {char.uuid.casefold() for char in profile.writable}
        for index, record in enumerate(records, 1):
            if not record.characteristic:
                raise ValueError(
                    f"record {index}: every replay TX record must name a characteristic"
                )
            if record.characteristic.casefold() not in writable_uuids:
                raise ValueError(
                    f"record {index}: characteristic {record.characteristic} "
                    "is not writable on this device"
                )
            bytes.fromhex(record.payload_hex)
        for record in records:
            assert record.characteristic is not None  # checked above
            await self.raw_write(
                record.characteristic,
                bytes.fromhex(record.payload_hex),
                allow_raw_write=True,
            )
            if delay:
                await asyncio.sleep(delay)
