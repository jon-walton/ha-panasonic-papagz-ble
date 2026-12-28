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

    def __init__(self, message: str, *, write_attempted: bool = False) -> None:
        super().__init__(message)
        self.write_attempted = write_attempted


class GattTransportError(PapagzClientError):
    """A connection, setup, or GATT write operation failed."""


_LOGGER = logging.getLogger(__name__)


class MissingIdentityError(PapagzClientError):
    """The transaction completed without a B1 DevID indication."""


class MissingStateError(PapagzClientError):
    """The transaction completed without an A1 confirmed-state indication."""


class UnconfirmedWriteError(MissingStateError):
    """A GATT write completed but no matching A1 indication arrived."""

    def __init__(self, message: str) -> None:
        super().__init__(message, write_attempted=True)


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
    """Perform serialized, connect-on-demand transactions for one BLE address.

    The protocol boundary remains pure: the injected connector is the fake GATT
    seam used by tests, while production lazily resolves through Home Assistant's
    Bluetooth registry and connects with bleak-retry-connector. The per-client
    lock is the last line of serialization for every poll and command targeting
    this air conditioner.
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
        command_setup_attempts: int = 2,
    ) -> None:
        self.address = address
        self._hass = hass
        self._device = device
        self._resolver = resolver
        self._connector = connector
        self._connect_timeout = connect_timeout
        self._indication_timeout = indication_timeout
        self._command_setup_attempts = max(1, command_setup_attempts)
        self._lock = asyncio.Lock()

    def _resolve_device(self) -> Any:
        if self._device is not None:
            return self._device
        if self._resolver is not None:
            return self._resolver(self.address)
        if self._hass is None:
            raise GattTransportError(
                f"no Bluetooth device route is available for {self.address}"
            )
        from homeassistant.components.bluetooth import async_ble_device_from_address

        device = async_ble_device_from_address(self._hass, self.address, connectable=True)
        if device is None:
            raise GattTransportError(f"no connectable Bluetooth route for {self.address}")
        return device

    async def _connect(self, device: Any) -> Any:
        async def connect() -> Any:
            if self._connector is not None:
                connected = self._connector(device, self._connect_timeout)
                return await connected if inspect.isawaitable(connected) else connected
            try:
                from bleak import BleakClient
                from bleak_retry_connector import establish_connection
            except ImportError as exc:  # pragma: no cover - manifest installs this
                raise GattTransportError(
                    "the bleak-retry-connector requirement is unavailable"
                ) from exc
            name = getattr(device, "name", None) or self.address
            return await establish_connection(
                BleakClient,
                device,
                name,
                disconnected_callback=None,
                max_attempts=1,
                timeout=self._connect_timeout,
            )

        try:
            return await asyncio.wait_for(connect(), timeout=self._connect_timeout)
        except TimeoutError:
            raise GattTransportError(
                f"PAPAGZ GATT connection to {self.address} timed out after "
                f"{self._connect_timeout:g}s"
            ) from None

    async def _cleanup_transport(self, transport: Any, *, notify_started: bool) -> None:
        """Best-effort teardown: cleanup cannot turn a confirmed transaction into a write."""

        if transport is None:
            return
        if notify_started:
            try:
                await transport.stop_notify(INDICATE_CHARACTERISTIC_UUID)
            except Exception as exc:  # diagnostics must not mask the transaction result
                _LOGGER.debug("PAPAGZ notification teardown failed for %s: %s", self.address, exc)
        try:
            await transport.disconnect()
        except Exception as exc:
            _LOGGER.debug("PAPAGZ disconnect failed for %s: %s", self.address, exc)

    async def async_write_command(
        self,
        frame: bytes,
        *,
        expected_power: bool | None = None,
        expected_mode: HvacMode | None = None,
        expected_temperature: int | None = None,
    ) -> ConfirmedState:
        """Write one frame once and return only a matching confirmed A1 state.

        Setup is retryable because no write has happened yet. Once the call to
        ``write_gatt_char`` begins, every outcome is final: the frame is never
        replayed, including after a GATT exception or a confirmation timeout.
        """

        async with self._lock:
            transport: Any | None = None
            notify_started = False
            last_setup_error: Exception | None = None
            for attempt in range(self._command_setup_attempts):
                transport = None
                notify_started = False
                initial_complete = asyncio.Event()
                confirmation_complete = asyncio.Event()
                initial_state: ConfirmedState | None = None
                confirmed: ConfirmedState | None = None
                protocol_error: ProtocolError | None = None
                awaiting_confirmation = False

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
                    nonlocal confirmed, initial_state, protocol_error, awaiting_confirmation
                    raw = bytes(data)
                    if not raw or raw[0] != 0xA1:
                        return
                    try:
                        state = decode_confirmed_state(raw)
                    except ProtocolError as exc:
                        protocol_error = exc
                        if awaiting_confirmation:
                            confirmation_complete.set()
                        else:
                            initial_complete.set()
                        return
                    if not awaiting_confirmation:
                        initial_state = state
                        initial_complete.set()
                    elif matches(state):
                        confirmed = state
                        confirmation_complete.set()

                try:
                    deadline = asyncio.get_running_loop().time() + self._connect_timeout
                    transport = await self._connect(self._resolve_device())
                    remaining = max(0.0, deadline - asyncio.get_running_loop().time())
                    await asyncio.wait_for(
                        transport.start_notify(
                            INDICATE_CHARACTERISTIC_UUID, handle_indication
                        ),
                        timeout=remaining,
                    )
                    notify_started = True
                    remaining = max(0.0, deadline - asyncio.get_running_loop().time())
                    await asyncio.wait_for(
                        transport.read_gatt_char(READ_CHARACTERISTIC_UUID),
                        timeout=remaining,
                    )
                    try:
                        await asyncio.wait_for(
                            initial_complete.wait(), timeout=self._indication_timeout
                        )
                    except TimeoutError:
                        raise MissingStateError(
                            "timed out waiting for the initial A1 confirmed-state indication"
                        ) from None
                    if protocol_error is not None:
                        raise protocol_error
                    if initial_state is None:
                        raise MissingStateError(
                            "no initial A1 confirmed-state indication was received"
                        )
                    awaiting_confirmation = True
                except asyncio.CancelledError:
                    await self._cleanup_transport(
                        transport, notify_started=notify_started
                    )
                    raise
                except Exception as exc:
                    last_setup_error = exc
                    await self._cleanup_transport(
                        transport, notify_started=notify_started
                    )
                    if attempt + 1 < self._command_setup_attempts:
                        _LOGGER.warning(
                            "PAPAGZ GATT setup failed for %s before write; retrying once: %s",
                            self.address,
                            exc,
                        )
                        continue
                    break
                else:
                    break
            else:  # pragma: no cover - the loop always breaks on success or exhaustion
                raise AssertionError("unreachable command setup loop")

            if not awaiting_confirmation or transport is None:
                error = last_setup_error or MissingStateError("command setup failed")
                _LOGGER.warning("PAPAGZ GATT failure for %s during setup: %s", self.address, error)
                if isinstance(error, (PapagzClientError, ProtocolError)):
                    raise error
                raise GattTransportError(
                    f"PAPAGZ GATT setup failed for {self.address}: {error}"
                ) from error

            try:
                protocol_error = None
                try:
                    # The write attempt starts before the await: after this point it
                    # is never safe to retry the frame automatically.
                    await transport.write_gatt_char(
                        WRITE_CHARACTERISTIC_UUID, frame, response=True
                    )
                except Exception as exc:
                    _LOGGER.warning(
                        "PAPAGZ GATT failure for %s while writing command: %s",
                        self.address,
                        exc,
                    )
                    raise GattTransportError(
                        f"PAPAGZ GATT write failed: {exc}", write_attempted=True
                    ) from exc
                try:
                    await asyncio.wait_for(
                        confirmation_complete.wait(), timeout=self._indication_timeout
                    )
                except TimeoutError:
                    _LOGGER.warning(
                        "PAPAGZ confirmation timeout for %s; write remains unconfirmed",
                        self.address,
                    )
                    raise UnconfirmedWriteError(
                        "the GATT write completed without a matching A1 confirmation"
                    ) from None
                if protocol_error is not None:
                    _LOGGER.warning(
                        "PAPAGZ confirmation failure for %s: %s",
                        self.address,
                        protocol_error,
                    )
                    raise UnconfirmedWriteError(
                        f"the GATT write received a malformed A1 confirmation: {protocol_error}"
                    ) from protocol_error
                if confirmed is None:
                    raise UnconfirmedWriteError(
                        "the GATT write completed without a matching A1 confirmation"
                    )
                return confirmed
            finally:
                await self._cleanup_transport(transport, notify_started=notify_started)

    async def async_read_snapshot(self) -> AirConditionerSnapshot:
        """Subscribe, trigger, and return one complete confirmed snapshot."""

        async with self._lock:
            transport: Any | None = None
            notify_started = False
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
                try:
                    deadline = asyncio.get_running_loop().time() + self._connect_timeout
                    transport = await self._connect(self._resolve_device())
                    remaining = max(0.0, deadline - asyncio.get_running_loop().time())
                    await asyncio.wait_for(
                        transport.start_notify(
                            INDICATE_CHARACTERISTIC_UUID, handle_indication
                        ),
                        timeout=remaining,
                    )
                    notify_started = True
                    remaining = max(0.0, deadline - asyncio.get_running_loop().time())
                    capability_bytes = await asyncio.wait_for(
                        transport.read_gatt_char(READ_CHARACTERISTIC_UUID),
                        timeout=remaining,
                    )
                    capabilities = decode_capabilities(capability_bytes)
                except (PapagzClientError, ProtocolError):
                    raise
                except TimeoutError:
                    raise GattTransportError(
                        f"PAPAGZ GATT setup for {self.address} exceeded "
                        f"{self._connect_timeout:g}s"
                    ) from None
                except Exception as exc:
                    _LOGGER.warning(
                        "PAPAGZ GATT failure for %s during poll setup: %s",
                        self.address,
                        exc,
                    )
                    raise GattTransportError(
                        f"PAPAGZ GATT poll failed for {self.address}: {exc}"
                    ) from exc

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
                if identity is None:
                    raise MissingIdentityError(
                        "no B1 DevID identity indication was received"
                    )
                if state is None:
                    raise MissingStateError(
                        "no A1 confirmed-state indication was received"
                    )
            finally:
                await self._cleanup_transport(transport, notify_started=notify_started)

            capability_payload = bytes(capability_bytes).decode("ascii").strip()
            return AirConditionerSnapshot(
                address=self.address,
                identity=identity,
                capabilities=capabilities,
                state=state,
                capability_payload=capability_payload,
            )
