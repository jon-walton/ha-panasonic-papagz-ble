"""Short-lived PAPAGZ GATT client using the pure protocol implementation."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import inspect
import logging
from typing import Any

from .const import (
    INDICATE_CHARACTERISTIC_UUID,
    READ_CHARACTERISTIC_UUID,
    WRITE_CHARACTERISTIC_UUID,
)
from .protocol import (
    Capabilities,
    ConfirmedState,
    HvacMode,
    Identity,
    ProtocolError,
    decode_capabilities,
    decode_confirmed_state,
    decode_identity,
)


class PapagzClientError(RuntimeError):
    """A PAPAGZ transaction failed at the client/transport boundary."""


_LOGGER = logging.getLogger(__name__)


class MissingIdentityError(PapagzClientError):
    """The transaction completed without a B1 DevID indication."""


class MissingStateError(PapagzClientError):
    """The transaction completed without an A1 confirmed-state indication."""


class UnconfirmedWriteError(MissingStateError):
    """A GATT write completed but no matching A1 indication arrived."""


@dataclass(frozen=True)
class AirConditionerSnapshot:
    """Capability, identity, and confirmed state from one GATT transaction."""

    address: str
    identity: Identity
    capabilities: Capabilities
    state: ConfirmedState
    capability_payload: str


Resolver = Callable[[str], Any]
Connector = Callable[[Any, float], Any | Awaitable[Any]]


class PapagzClient:
    """Perform serialized, connect-on-demand reads for one BLE address.

    The protocol boundary remains pure: the injected connector is the fake GATT
    seam used by tests, while production lazily resolves through Home Assistant's
    Bluetooth registry and connects with bleak-retry-connector.
    """

    def __init__(
        self,
        *,
        address: str,
        hass: Any | None = None,
        device: Any | None = None,
        resolver: Resolver | None = None,
        connector: Connector | None = None,
        connect_timeout: float = 15.0,
        indication_timeout: float = 5.0,
    ) -> None:
        self.address = address
        self._hass = hass
        self._device = device
        self._resolver = resolver
        self._connector = connector
        self._connect_timeout = connect_timeout
        self._indication_timeout = indication_timeout
        self._lock = asyncio.Lock()

    def _resolve_device(self) -> Any:
        if self._device is not None:
            return self._device
        if self._resolver is not None:
            return self._resolver(self.address)
        if self._hass is None:
            raise PapagzClientError(f"no Bluetooth device route is available for {self.address}")
        from homeassistant.components.bluetooth import async_ble_device_from_address

        device = async_ble_device_from_address(self._hass, self.address, connectable=True)
        if device is None:
            raise PapagzClientError(f"no connectable Bluetooth route for {self.address}")
        return device

    async def _connect(self, device: Any) -> Any:
        if self._connector is not None:
            connected = self._connector(device, self._connect_timeout)
            return await connected if inspect.isawaitable(connected) else connected
        try:
            from bleak import BleakClient
            from bleak_retry_connector import establish_connection
        except ImportError as exc:  # pragma: no cover - HA installs the manifest requirement
            raise PapagzClientError("the bleak-retry-connector requirement is unavailable") from exc
        name = getattr(device, "name", None) or self.address
        return await establish_connection(
            BleakClient,
            device,
            name,
            disconnected_callback=None,
            max_attempts=1,
            timeout=self._connect_timeout,
        )

    async def async_write_command(
        self,
        frame: bytes,
        *,
        expected_power: bool | None = None,
        expected_mode: HvacMode | None = None,
        expected_temperature: int | None = None,
    ) -> ConfirmedState:
        """Write one frame and return only a matching confirmed A1 state."""

        async with self._lock:
            transport = await self._connect(self._resolve_device())
            confirmed: ConfirmedState | None = None
            protocol_error: ProtocolError | None = None
            complete = asyncio.Event()

            def matches(state: ConfirmedState) -> bool:
                return (
                    (expected_power is None or state.power is expected_power)
                    and (expected_mode is None or state.mode == expected_mode)
                    and (
                        expected_temperature is None
                        or state.target_temperature == expected_temperature
                    )
                )

            def handle_indication(_sender: Any, data: bytearray) -> None:
                nonlocal confirmed, protocol_error
                raw = bytes(data)
                if not raw or raw[0] != 0xA1:
                    return
                try:
                    state = decode_confirmed_state(raw)
                except ProtocolError as exc:
                    protocol_error = exc
                    complete.set()
                    return
                if matches(state):
                    confirmed = state
                    complete.set()

            try:
                await transport.start_notify(INDICATE_CHARACTERISTIC_UUID, handle_indication)
                try:
                    await transport.write_gatt_char(
                        WRITE_CHARACTERISTIC_UUID, frame, response=True
                    )
                    try:
                        await asyncio.wait_for(
                            complete.wait(), timeout=self._indication_timeout
                        )
                    except TimeoutError:
                        _LOGGER.warning(
                            "PAPAGZ write to %s completed but confirmation is unconfirmed",
                            self.address,
                        )
                        raise UnconfirmedWriteError(
                            "the GATT write completed without a matching A1 confirmation"
                        ) from None
                    if protocol_error is not None:
                        raise protocol_error
                    if confirmed is None:  # defensive for malformed event handling
                        raise UnconfirmedWriteError(
                            "the GATT write completed without a matching A1 confirmation"
                        )
                finally:
                    await transport.stop_notify(INDICATE_CHARACTERISTIC_UUID)
            finally:
                await transport.disconnect()

            return confirmed

    async def async_read_snapshot(self) -> AirConditionerSnapshot:
        """Subscribe, trigger, and return one complete confirmed snapshot."""

        async with self._lock:
            transport = await self._connect(self._resolve_device())
            identity: Identity | None = None
            state: ConfirmedState | None = None
            protocol_error: ProtocolError | None = None
            complete = asyncio.Event()

            def handle_indication(_sender: Any, data: bytearray) -> None:
                nonlocal identity, state, protocol_error
                raw = bytes(data)
                if not raw:
                    return
                try:
                    if raw[0] == 0xB1:
                        identity = decode_identity(raw)
                    elif raw[0] == 0xA1:
                        state = decode_confirmed_state(raw)
                except ProtocolError as exc:
                    protocol_error = exc
                    complete.set()
                    return
                if identity is not None and state is not None:
                    complete.set()

            try:
                await transport.start_notify(INDICATE_CHARACTERISTIC_UUID, handle_indication)
                try:
                    capability_bytes = await transport.read_gatt_char(READ_CHARACTERISTIC_UUID)
                    capabilities = decode_capabilities(capability_bytes)
                    try:
                        await asyncio.wait_for(
                            complete.wait(), timeout=self._indication_timeout
                        )
                    except TimeoutError:
                        if identity is None:
                            raise MissingIdentityError(
                                "timed out waiting for the B1 DevID identity indication"
                            ) from None
                        raise MissingStateError(
                            "timed out waiting for the A1 confirmed-state indication"
                        ) from None
                    if protocol_error is not None:
                        raise protocol_error
                    if identity is None:  # defensive: event can be set by malformed frames
                        raise MissingIdentityError("no B1 DevID identity indication was received")
                    if state is None:
                        raise MissingStateError("no A1 confirmed-state indication was received")
                finally:
                    await transport.stop_notify(INDICATE_CHARACTERISTIC_UUID)
            finally:
                await transport.disconnect()

            capability_payload = bytes(capability_bytes).decode("ascii").strip()
            return AirConditionerSnapshot(
                address=self.address,
                identity=identity,
                capabilities=capabilities,
                state=state,
                capability_payload=capability_payload,
            )
