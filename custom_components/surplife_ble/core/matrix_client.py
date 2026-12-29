"""Persistent BLE client for Surplife LED Matrix panels.

Framing and the connection model are based on dsalaj/surplife-matrix-ble (MIT).
See NOTICE.md for attribution.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import replace
from datetime import datetime
from typing import Any, Protocol, cast

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from .matrix_protocol import (
    MAX_SEGMENT,
    NOTIFY_UUID,
    WRITE_UUID,
    MatrixProtocolError,
    MatrixSession,
    MatrixStatus,
    UploadResult,
)
from .models import LightState, ProtocolResolution

_LOGGER = logging.getLogger(__name__)
_DISCONNECT_TIMEOUT_SECONDS = 10.0
MATRIX_CODEC = "iotbt-ea81-matrix"
MATRIX_TRANSPORT = "magichome2-v1"

type ClientFactory = Callable[[BLEDevice], Any | Awaitable[Any]]
type Clock = Callable[[], datetime]


class MatrixBleakClientLike(Protocol):
    """The subset of a Bleak client used by MatrixClient."""

    is_connected: bool

    async def connect(self) -> bool: ...
    async def disconnect(self) -> bool: ...
    async def start_notify(self, characteristic: str, callback: Callable[..., Any]) -> None: ...
    async def stop_notify(self, characteristic: str) -> None: ...
    async def write_gatt_char(
        self, characteristic: str, data: bytes, response: bool | None = None
    ) -> None: ...


class MatrixTransport:
    """Write pre-framed Matrix packets to a Bleak client's FF01 characteristic."""

    def __init__(self, client: MatrixBleakClientLike) -> None:
        self._client = client
        self._write_lock = asyncio.Lock()

    async def write(self, packet: bytes) -> None:
        # Large upload segments need GATT delivery confirmation; small commands
        # must stay write-without-response for the panel to emit its notifications.
        response = len(packet) > 64
        async with self._write_lock:
            await self._client.write_gatt_char(WRITE_UUID, packet, response=response)
            if not response:
                # The app waits for onCharacteristicWrite before queueing the next
                # write; Bleak has no callback here, so leave a short delivery gap.
                await asyncio.sleep(0.02)


class MatrixClient:
    """Hold one long-lived Matrix BLE session and serialize all traffic."""

    def __init__(
        self,
        device: BLEDevice,
        advertisement: AdvertisementData | None = None,
        *,
        width: int,
        height: int,
        product_id: int | None = None,
        client_factory: ClientFactory | None = None,
        clock: Clock | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        connected_listener: Callable[[], None] | None = None,
        disconnected_listener: Callable[[], None] | None = None,
    ) -> None:
        self.device = device
        self.advertisement = advertisement
        self.width = width
        self.height = height
        self.product_id = product_id
        self._client_factory = client_factory
        self._clock = clock or datetime.now
        self._sleep = sleep
        self._connected_listener = connected_listener
        self._disconnected_listener = disconnected_listener
        self._client: MatrixBleakClientLike | None = None
        self._session: MatrixSession | None = None
        self._max_segment = MAX_SEGMENT
        self._intentional_disconnect = False
        # The existing light entity and diagnostics expect this attribute.
        self.strip_profile = None
        self.resolution: ProtocolResolution | None = None
        self.state: LightState | None = None

    @property
    def connected(self) -> bool:
        """True while the GATT link is open; ready state is in ``resolved``."""
        return bool(self._client is not None and self._client.is_connected)

    @property
    def resolved(self) -> bool:
        """True after a successful init handshake on the current link."""
        return self._session is not None and self._session.status is not None

    @property
    def segments(self) -> None:
        """Matrix panels do not expose strip segments through this client."""
        return None

    @property
    def matrix_status(self) -> MatrixStatus | None:
        return self._session.status if self._session is not None else None

    @property
    def grid_size(self) -> tuple[int, int]:
        status = self.matrix_status
        if status is not None:
            return status.width, status.height
        return self.width, self.height

    def set_ble_device(
        self,
        device: BLEDevice,
        advertisement: AdvertisementData | None = None,
    ) -> None:
        self.device = device
        self.advertisement = advertisement

    async def connect(self) -> None:
        """Connect, subscribe, and perform the complete two-status handshake."""
        if self.connected and self.resolved:
            return
        if self._client is not None:
            await self.disconnect()
        self._intentional_disconnect = False
        factory = self._client_factory
        client: Any = factory(self.device) if factory is not None else self._establish_default()
        if inspect.isawaitable(client):
            client = await client
        bleak_client = cast(MatrixBleakClientLike, client)
        self._client = bleak_client
        try:
            if not bleak_client.is_connected:
                await bleak_client.connect()
            mtu = await self._acquire_mtu(bleak_client)
            if mtu is not None:
                if mtu < 31:
                    raise RuntimeError(f"ATT MTU {mtu} is too small for Matrix commands")
                self._max_segment = min(MAX_SEGMENT, mtu - 21)
            session = MatrixSession(
                MatrixTransport(bleak_client),
                max_segment=self._max_segment,
                sleep=self._sleep,
            )

            def _on_notify(_sender: Any, data: bytearray) -> None:
                try:
                    session.feed_notification(bytes(data))
                except MatrixProtocolError as err:
                    _LOGGER.warning("Ignoring malformed Matrix notification: %s", err)

            await bleak_client.start_notify(NOTIFY_UUID, _on_notify)
            status = await session.initialize(self._clock())
            self._session = session
            self.width = status.width
            self.height = status.height
            self.product_id = status.product_id
            self._apply_status(status)
            if self._connected_listener is not None:
                self._connected_listener()
        except Exception:
            await self._clear_client_cache(bleak_client)
            with suppress(Exception):
                await bleak_client.disconnect()
            self._client = None
            self._session = None
            raise

    def mark_disconnected(self, client: Any | None = None) -> None:
        """Clear session state; notify the coordinator for unexpected drops only."""
        if client is not None and client is not self._client:
            return
        if self._session is None:
            return
        unexpected = client is not None and not self._intentional_disconnect
        self._session = None
        if unexpected and self._disconnected_listener is not None:
            self._disconnected_listener()

    async def disconnect(self) -> None:
        """Close the transport deterministically without triggering reconnect."""
        self._intentional_disconnect = True
        client = self._client
        self._session = None
        if client is None:
            return
        try:
            await self._clear_client_cache(client)
            with suppress(Exception):
                await client.stop_notify(NOTIFY_UUID)
            if client.is_connected:
                try:
                    async with asyncio.timeout(_DISCONNECT_TIMEOUT_SECONDS):
                        await client.disconnect()
                except TimeoutError:
                    _LOGGER.warning("Timed out while disconnecting Matrix BLE client")
        finally:
            self._client = None

    @staticmethod
    async def _clear_client_cache(client: MatrixBleakClientLike) -> None:
        target: object = client
        clear = getattr(target, "clear_cache", None)
        if clear is None:
            return
        if isinstance(target, BleakClient) and not hasattr(BleakClient, "clear_cache"):
            # bleak-retry-connector wraps its no-op clear_cache with a warning.
            return
        try:
            result = clear()
            if inspect.isawaitable(result):
                await result
        except Exception as err:
            _LOGGER.warning("Could not clear Matrix GATT cache: %s", err)

    async def query_state(self) -> LightState | None:
        """Return the ACK-maintained state without sending a status poll."""
        if not self.resolved:
            await self.connect()
        return self.state

    async def set_power(self, turn_on: bool) -> None:
        session = self._require_session()
        self._apply_status(await session.power(turn_on))

    async def set_brightness(self, brightness: int) -> None:
        session = self._require_session()
        self._apply_status(await session.brightness(brightness))

    async def set_speed(self, speed: int) -> None:
        session = self._require_session()
        await session.speed(speed)
        if self.state is not None:
            self.state = replace(self.state, speed=speed, assumed=False)

    async def set_clock(self, style: int) -> None:
        session = self._require_session()
        await session.clock(style)

    async def upload_gif(self, gif: bytes, *, speed: int = 50) -> UploadResult:
        session = self._require_session()
        result = await session.upload_gif(gif, speed=speed)
        if self.state is not None:
            self.state = replace(self.state, speed=speed, assumed=False)
        return result

    async def _acquire_mtu(self, client: MatrixBleakClientLike) -> int | None:
        acquire = getattr(getattr(client, "_backend", None), "_acquire_mtu", None)
        if acquire is not None:
            try:
                await acquire()
            except Exception as err:
                _LOGGER.debug("Could not acquire Matrix ATT MTU: %s", err)
        mtu = getattr(client, "mtu_size", None)
        _LOGGER.debug("Matrix client connected with ATT MTU %s", mtu)
        return mtu if isinstance(mtu, int) else None

    def _require_session(self) -> MatrixSession:
        if self._session is None or not self.resolved:
            raise ConnectionError("Matrix BLE session is not ready")
        return self._session

    def _apply_status(self, status: MatrixStatus) -> None:
        self.state = LightState(
            power=status.power,
            brightness=round(status.brightness * 255 / 100),
            white=0,
            speed=status.speed,
            product_id=status.product_id or self.product_id,
            assumed=False,
        )
        self.resolution = ProtocolResolution(
            frame_family="extended-ea81",
            codec=MATRIX_CODEC,
            confidence=1.0,
            repeatable=True,
            transport=MATRIX_TRANSPORT,
            model_num=status.product_id or self.product_id,
            capabilities={"power", "brightness", "matrix", "gif"},
            source_packet_hex="",
            notes=["Matrix panel dimensions and status verified by the init handshake."],
            product_id=status.product_id or self.product_id,
        )

    async def _establish_default(self) -> Any:
        from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

        return await establish_connection(
            BleakClientWithServiceCache,
            self.device,
            self.device.address,
            lambda disconnected: self.mark_disconnected(disconnected),
            max_attempts=1,
            use_services_cache=True,
            ble_device_callback=lambda: self.device,
            timeout=_DISCONNECT_TIMEOUT_SECONDS,
        )
