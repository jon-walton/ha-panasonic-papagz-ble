"""Short-lived PAPAGZ GATT client using the pure protocol implementation."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace, replace
import inspect
import logging
from typing import Any

from .const import (
    DOMAIN,
    INDICATE_CHARACTERISTIC_UUID,
    READ_CHARACTERISTIC_UUID,
    WRITE_CHARACTERISTIC_UUID,
)
from .indication import PapagzIndicationCollection, start_indication_subscription
from .protocol import (
    Capabilities,
    CommandIntent,
    ConfirmedState,
    Identity,
    ProtocolError,
    decode_capabilities,
)


class PapagzClientError(RuntimeError):
    """A PAPAGZ transaction failed at the client/transport boundary."""

    def __init__(self, message: str, *, write_attempted: bool = False) -> None:
        super().__init__(message)
        self.write_attempted = write_attempted


class GattTransportError(PapagzClientError):
    """A connection, setup, or GATT write operation failed."""


class IdentityMismatchError(PapagzClientError):
    """A BLE route resolved to a different air conditioner than expected."""


class UnsupportedTemperatureStepError(PapagzClientError):
    """A BLE route reports a temperature step this integration cannot write."""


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


@dataclass(frozen=True)
class _InitialSession:
    """Connected transport and validated initial identity/state snapshot."""

    transport: Any
    collection: PapagzIndicationCollection
    capabilities: Capabilities
    capability_payload: str
    state: ConfirmedState


BleDeviceResolver = Callable[[str], Any]
BleConnector = Callable[[Any, float], Any | Awaitable[Any]]
_ROUTE_TRANSACTION_LOCKS = "route_transaction_locks"


def _route_transaction_lock(hass: Any | None, address: str) -> asyncio.Lock:
    """Share the GATT transaction lock among clients targeting one route."""

    if hass is None:
        return asyncio.Lock()
    runtime = getattr(hass, "data", None)
    if not isinstance(runtime, dict):
        return asyncio.Lock()
    integration_data = runtime.setdefault(DOMAIN, {})
    locks = integration_data.setdefault(_ROUTE_TRANSACTION_LOCKS, {})
    return locks.setdefault(address, asyncio.Lock())


def _is_missing_characteristic_error(exc: BaseException) -> bool:
    """Return whether a GATT exception indicates a stale or missing service cache."""

    return "not found" in str(exc).lower()


def validate_route(
    *,
    identity: Identity,
    capabilities: Capabilities,
    expected_identity: Identity | None = None,
) -> None:
    """Validate that a resolved BLE route matches the expected unit and step."""

    if expected_identity is not None and identity.dev_id != expected_identity.dev_id:
        raise IdentityMismatchError(
            "the BLE address resolved to a different PAPAGZ DevID; "
            f"expected {expected_identity.dev_id}, received {identity.dev_id}"
        )
    if capabilities.temperature_step != 1.0:
        raise UnsupportedTemperatureStepError(
            "this air conditioner uses an unsupported fractional temperature step"
        )


def _scale_state_temperature(
    capabilities: Capabilities, state: ConfirmedState
) -> ConfirmedState:
    return replace(
        state,
        target_temperature=capabilities.decode_temperature(state.target_temperature),
    )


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
        ble_device: Any | None = None,
        ble_device_resolver: BleDeviceResolver | None = None,
        connector: BleConnector | None = None,
        expected_identity: Identity | None = None,
        connect_timeout: float = 15.0,
        gatt_operation_timeout: float | None = None,
        teardown_timeout: float = 10.0,
        indication_timeout: float = 5.0,
        command_setup_attempts: int = 2,
        session_linger_seconds: float = 0.0,
        disconnect_cooldown: float = 0.0,
    ) -> None:
        self.address = address
        self._hass = hass
        self._ble_device = ble_device
        self._ble_device_resolver = ble_device_resolver
        self._connector = connector
        self._expected_identity = expected_identity
        self._connect_timeout = connect_timeout
        self._gatt_operation_timeout = gatt_operation_timeout or connect_timeout
        self._teardown_timeout = teardown_timeout
        self._indication_timeout = indication_timeout
        self._command_setup_attempts = max(1, command_setup_attempts)
        self._session_linger_seconds = max(0.0, session_linger_seconds)
        self._disconnect_cooldown = max(0.0, disconnect_cooldown)
        self._lock = _route_transaction_lock(hass, address)
        self._active_session: _InitialSession | None = None
        self._linger_task: asyncio.Task[None] | None = None
        self._last_disconnect_at: float | None = None
        self._refresh_services_cache = False

    def _validate_route(
        self,
        *,
        identity: Identity,
        capabilities: Capabilities,
        expected_identity: Identity | None = None,
    ) -> None:
        validate_route(
            identity=identity,
            capabilities=capabilities,
            expected_identity=expected_identity or self._expected_identity,
        )

    def _resolve_ble_device(self, ble_device: Any | None = None) -> Any:
        if ble_device is not None:
            return ble_device
        if self._ble_device is not None:
            return self._ble_device
        if self._ble_device_resolver is not None:
            return self._ble_device_resolver(self.address)
        if self._hass is None:
            raise GattTransportError(
                f"no Bluetooth device route is available for {self.address}"
            )
        from homeassistant.components.bluetooth import async_ble_device_from_address

        ble_device = async_ble_device_from_address(
            self._hass, self.address, connectable=True
        )
        if ble_device is None:
            raise GattTransportError(f"no connectable Bluetooth route for {self.address}")
        return ble_device

    async def _connect(self, ble_device: Any) -> Any:
        if self._disconnect_cooldown > 0 and self._last_disconnect_at is not None:
            elapsed = asyncio.get_running_loop().time() - self._last_disconnect_at
            remaining_cooldown = self._disconnect_cooldown - elapsed
            if remaining_cooldown > 0:
                await asyncio.sleep(remaining_cooldown)

        async def connect() -> Any:
            if self._connector is not None:
                connected = self._connector(ble_device, self._connect_timeout)
                return await connected if inspect.isawaitable(connected) else connected
            try:
                from bleak import BleakClient
                import bleak_retry_connector
                from bleak_retry_connector import establish_connection
            except ImportError as exc:  # pragma: no cover - manifest installs this
                raise GattTransportError(
                    "the bleak-retry-connector requirement is unavailable"
                ) from exc
            if self._refresh_services_cache:
                clear_cache = getattr(bleak_retry_connector, "clear_cache", None)
                if callable(clear_cache):
                    try:
                        cleared = clear_cache(self.address)
                        if inspect.isawaitable(cleared):
                            await cleared
                    except Exception as exc:
                        _LOGGER.debug(
                            "PAPAGZ GATT cache clear failed for %s: %s",
                            self.address,
                            exc,
                        )
            name = getattr(ble_device, "name", None) or self.address
            ble_device_callback = (
                (lambda: self._resolve_ble_device())
                if self._ble_device is None and self._hass is not None
                else None
            )
            return await establish_connection(
                BleakClient,
                ble_device,
                name,
                disconnected_callback=None,
                max_attempts=3,
                ble_device_callback=ble_device_callback,
                timeout=self._connect_timeout,
                use_services_cache=not self._refresh_services_cache,
            )

        try:
            return await asyncio.wait_for(connect(), timeout=self._connect_timeout)
        except TimeoutError:
            self._refresh_services_cache = True
            raise GattTransportError(
                f"PAPAGZ GATT connection to {self.address} timed out after "
                f"{self._connect_timeout:g}s"
            ) from None

    async def _cleanup_transport(self, transport: Any, *, notify_started: bool) -> None:
        """Best-effort teardown: cleanup cannot turn a confirmed transaction into a write."""

        if transport is None:
            return
        if notify_started:
            stop_notify_timeout = min(self._teardown_timeout, 2.0)
            try:
                await asyncio.wait_for(
                    transport.stop_notify(INDICATE_CHARACTERISTIC_UUID),
                    timeout=stop_notify_timeout,
                )
            except TimeoutError:
                _LOGGER.debug(
                    "PAPAGZ notification teardown timed out for %s after %gs",
                    self.address,
                    stop_notify_timeout,
                )
            except Exception as exc:  # diagnostics must not mask the transaction result
                _LOGGER.debug(
                    "PAPAGZ notification teardown failed for %s: %s",
                    self.address,
                    exc,
                )
        try:
            await asyncio.wait_for(
                transport.disconnect(), timeout=self._teardown_timeout
            )
        except TimeoutError:
            _LOGGER.debug(
                "PAPAGZ disconnect timed out for %s after %gs",
                self.address,
                self._teardown_timeout,
            )
        except Exception as exc:
            _LOGGER.debug("PAPAGZ disconnect failed for %s: %s", self.address, exc)
        finally:
            try:
                self._last_disconnect_at = asyncio.get_running_loop().time()
            except RuntimeError:
                pass

    def _cancel_linger_task(self) -> None:
        task = self._linger_task
        self._linger_task = None
        if task is not None and not task.done():
            task.cancel()

    async def _close_active_session_unlocked(self) -> None:
        session = self._active_session
        self._active_session = None
        if session is not None:
            await self._cleanup_transport(session.transport, notify_started=True)

    async def _async_linger_close(self) -> None:
        try:
            await asyncio.sleep(self._session_linger_seconds)
        except asyncio.CancelledError:
            return
        async with self._lock:
            if self._linger_task is asyncio.current_task():
                self._linger_task = None
                await self._close_active_session_unlocked()

    async def async_close(self) -> None:
        """Close any lingering BLE session and cancel its idle timer."""

        self._cancel_linger_task()
        async with self._lock:
            self._cancel_linger_task()
            await self._close_active_session_unlocked()

    def _schedule_session_linger(
        self, session: _InitialSession, confirmed_state: ConfirmedState
    ) -> None:
        self._cancel_linger_task()
        self._active_session = replace(session, state=confirmed_state)
        self._linger_task = asyncio.create_task(self._async_linger_close())

    async def _connect_and_read_initial_state(
        self,
        *,
        ble_device: Any | None = None,
        expected_identity: Identity | None = None,
    ) -> _InitialSession:
        """Connect, subscribe, read 0xB008, wait for B1/A1, and validate route."""

        transport: Any | None = None
        notify_started = False
        collection = PapagzIndicationCollection(require_identity=True)

        try:
            deadline = asyncio.get_running_loop().time() + self._connect_timeout
            try:
                transport = await self._connect(
                    self._resolve_ble_device(ble_device=ble_device)
                )
            except (PapagzClientError, ProtocolError, asyncio.CancelledError):
                raise
            except Exception as exc:
                raise GattTransportError(
                    f"PAPAGZ GATT connect failed for {self.address}: {exc}"
                ) from exc
            remaining = max(0.0, deadline - asyncio.get_running_loop().time())
            try:
                await start_indication_subscription(
                    transport, collection, timeout=remaining
                )
                notify_started = True
            except TimeoutError:
                raise GattTransportError(
                    f"PAPAGZ GATT setup for {self.address} exceeded "
                    f"{self._connect_timeout:g}s"
                ) from None
            except (PapagzClientError, ProtocolError, asyncio.CancelledError):
                raise
            except Exception as exc:
                if _is_missing_characteristic_error(exc):
                    self._refresh_services_cache = True
                raise GattTransportError(
                    f"PAPAGZ GATT start_notify failed for {self.address}: {exc}"
                ) from exc
            remaining = max(0.0, deadline - asyncio.get_running_loop().time())
            try:
                capability_bytes = await asyncio.wait_for(
                    transport.read_gatt_char(READ_CHARACTERISTIC_UUID),
                    timeout=remaining,
                )
            except TimeoutError:
                raise GattTransportError(
                    f"PAPAGZ GATT setup for {self.address} exceeded "
                    f"{self._connect_timeout:g}s"
                ) from None
            except (PapagzClientError, ProtocolError, asyncio.CancelledError):
                raise
            except Exception as exc:
                if _is_missing_characteristic_error(exc):
                    self._refresh_services_cache = True
                raise GattTransportError(
                    f"PAPAGZ GATT 0xB008 read failed for {self.address}: {exc}"
                ) from exc
            self._refresh_services_cache = False
            capabilities = decode_capabilities(capability_bytes)
            try:
                await collection.wait(self._indication_timeout)
            except TimeoutError:
                if collection.identity is None:
                    detail = (
                        f" ({collection.describe_timeout(self._indication_timeout, phase='initial')})"
                        if (
                            collection.incomplete_a1_count > 0
                            or collection.a1_frame_count > 0
                            or collection.unexpected_frames
                        )
                        else ""
                    )
                    raise MissingIdentityError(
                        "timed out waiting for the initial B1 DevID identity indication"
                        f"{detail}"
                    ) from None
                detail = (
                    f" ({collection.describe_timeout(self._indication_timeout, phase='initial')})"
                    if (
                        collection.incomplete_a1_count > 0
                        or collection.unexpected_frames
                    )
                    else ""
                )
                raise MissingStateError(
                    "timed out waiting for the initial A1 confirmed-state indication"
                    f"{detail}"
                ) from None
            if collection.protocol_error is not None:
                raise collection.protocol_error
            if collection.identity is None:
                raise MissingIdentityError(
                    "no initial B1 DevID identity indication was received"
                )
            if collection.state is None:
                raise MissingStateError(
                    "no initial A1 confirmed-state indication was received"
                )
            self._validate_route(
                identity=collection.identity,
                capabilities=capabilities,
                expected_identity=expected_identity,
            )
        except BaseException:
            await self._cleanup_transport(transport, notify_started=notify_started)
            raise

        return _InitialSession(
            transport=transport,
            collection=collection,
            capabilities=capabilities,
            capability_payload=bytes(capability_bytes).decode("ascii").strip(),
            state=_scale_state_temperature(capabilities, collection.state),
        )

    async def async_write_command(
        self,
        frame: bytes,
        *,
        expected: CommandIntent,
        expected_identity: Identity | None = None,
        readback_epcs: frozenset[int] = frozenset(),
    ) -> ConfirmedState:
        """Write one frame once and return only a matching confirmed A1 state.

        Setup is retryable because no write has happened yet. Once the call to
        ``write_gatt_char`` begins, every outcome is final: the frame is never
        replayed, including after a GATT exception or a confirmation timeout.
        """

        async with self._lock:
            self._cancel_linger_task()
            session: _InitialSession | None = None
            transport: Any | None = None
            notify_started = False
            last_setup_error: Exception | None = None

            if self._active_session is not None:
                lingered = self._active_session
                self._active_session = None
                if getattr(lingered.transport, "is_connected", True):
                    session = lingered
                else:
                    await self._cleanup_transport(lingered.transport, notify_started=True)

            if session is not None:
                transport = session.transport
                notify_started = True
                collection = session.collection
                capabilities = session.capabilities
                pre_write_state = session.state
                collection.state = pre_write_state
                collection.expect(
                    expected,
                    allow_omitted_epcs=frozenset({0x6C01, 0xC101}),
                )
                awaiting_confirmation = True
            else:
                awaiting_confirmation = False
                for attempt in range(self._command_setup_attempts):
                    transport = None
                    notify_started = False
                    awaiting_confirmation = False

                    try:
                        session = await self._connect_and_read_initial_state(
                            expected_identity=expected_identity
                        )
                        transport = session.transport
                        notify_started = True
                        collection = session.collection
                        capabilities = session.capabilities
                        pre_write_state = session.state
                        collection.expect(
                            expected,
                            allow_omitted_epcs=frozenset({0x6C01, 0xC101}),
                        )
                        awaiting_confirmation = True
                    except asyncio.CancelledError:
                        raise
                    except (IdentityMismatchError, UnsupportedTemperatureStepError) as exc:
                        last_setup_error = exc
                        break
                    except Exception as exc:
                        last_setup_error = exc
                        if attempt + 1 < self._command_setup_attempts:
                            delay = 0.25 * (attempt + 1)
                            _LOGGER.warning(
                                "PAPAGZ GATT setup failed for %s before write "
                                "(attempt %d/%d); retrying in %.2fs: %s",
                                self.address,
                                attempt + 1,
                                self._command_setup_attempts,
                                delay,
                                exc,
                            )
                            await asyncio.sleep(delay)
                            continue
                        break
                    else:
                        break
                else:  # pragma: no cover - the loop always breaks on success or exhaustion
                    raise AssertionError("unreachable command setup loop")

            if not awaiting_confirmation or transport is None or session is None:
                error = last_setup_error or MissingStateError("command setup failed")
                _LOGGER.warning("PAPAGZ GATT failure for %s during setup: %s", self.address, error)
                if isinstance(error, (PapagzClientError, ProtocolError)):
                    raise error
                raise GattTransportError(
                    f"PAPAGZ GATT setup failed for {self.address}: {error}"
                ) from error

            try:
                try:
                    # The write attempt starts before the await: after this point it
                    # is never safe to retry the frame automatically.
                    try:
                        await asyncio.wait_for(
                            transport.write_gatt_char(
                                WRITE_CHARACTERISTIC_UUID, frame, response=True
                            ),
                            timeout=self._gatt_operation_timeout,
                        )
                    except TimeoutError:
                        raise GattTransportError(
                            f"PAPAGZ GATT write to {self.address} timed out after "
                            f"{self._gatt_operation_timeout:g}s",
                            write_attempted=True,
                        ) from None
                except Exception as exc:
                    if _is_missing_characteristic_error(exc):
                        self._refresh_services_cache = True
                    _LOGGER.warning(
                        "PAPAGZ GATT failure for %s while writing command: %s",
                        self.address,
                        exc,
                    )
                    raise GattTransportError(
                        f"PAPAGZ GATT write failed: {exc}", write_attempted=True
                    ) from exc
                missing_readback: frozenset[int] = frozenset()
                try:
                    await collection.wait(self._indication_timeout)
                except TimeoutError:
                    if (
                        expected.matches(
                            pre_write_state,
                            allow_omitted_epcs=frozenset({0x6C01, 0xC101})
                            - readback_epcs,
                        )
                        and not collection.saw_unmatched_state
                    ):
                        _LOGGER.info(
                            "PAPAGZ %s accepted an idempotent command without a "
                            "new A1; reusing the immediately preceding full state",
                            self.address,
                        )
                        if self._session_linger_seconds > 0:
                            self._schedule_session_linger(session, pre_write_state)
                            transport = None
                            notify_started = False
                        return pre_write_state
                    if readback_epcs and not collection.saw_unmatched_state:
                        _LOGGER.info(
                            "PAPAGZ %s emitted no post-write A1 within %gs for %s; "
                            "verifying via read-only 0xB008 readback",
                            self.address,
                            self._indication_timeout,
                            ", ".join(f"0x{epc:04X}" for epc in sorted(readback_epcs)),
                        )
                        missing_readback = readback_epcs
                    else:
                        reason = collection.describe_timeout(self._indication_timeout)
                        _LOGGER.warning(
                            "PAPAGZ confirmation timeout for %s; write remains unconfirmed (%s)",
                            self.address,
                            reason,
                        )
                        raise UnconfirmedWriteError(
                            f"the GATT write completed, but {reason}"
                        ) from None
                else:
                    if collection.protocol_error is not None:
                        _LOGGER.warning(
                            "PAPAGZ confirmation failure for %s: %s",
                            self.address,
                            collection.protocol_error,
                        )
                        raise UnconfirmedWriteError(
                            "the GATT write received a malformed A1 confirmation: "
                            f"{collection.protocol_error}"
                        ) from collection.protocol_error
                    if collection.state is None:
                        raise UnconfirmedWriteError(
                            "the GATT write completed without a matching A1 confirmation"
                        )
                    missing_readback = readback_epcs - set(collection.state.properties)
                    if not missing_readback:
                        confirmed = _scale_state_temperature(
                            capabilities, collection.state
                        )
                        if self._session_linger_seconds > 0:
                            self._schedule_session_linger(session, confirmed)
                            transport = None
                            notify_started = False
                        return confirmed

                await self._cleanup_transport(transport, notify_started=notify_started)
                transport = None
                notify_started = False
                snapshot: AirConditionerSnapshot | None = None
                for readback_attempt in range(self._command_setup_attempts):
                    try:
                        snapshot = await self._async_read_snapshot_unlocked(
                            expected_identity=expected_identity,
                            context="0xB008 readback",
                        )
                        break
                    except (MissingIdentityError, MissingStateError, ProtocolError) as exc:
                        raise UnconfirmedWriteError(
                            f"the fresh-connection 0xB008 readback failed: {exc}"
                        ) from exc
                    except GattTransportError as exc:
                        if readback_attempt + 1 < self._command_setup_attempts:
                            delay = 0.25 * (readback_attempt + 1)
                            _LOGGER.warning(
                                "PAPAGZ 0xB008 readback failed for %s "
                                "(attempt %d/%d); retrying in %.2fs: %s",
                                self.address,
                                readback_attempt + 1,
                                self._command_setup_attempts,
                                delay,
                                exc,
                            )
                            await asyncio.sleep(delay)
                            continue
                        raise GattTransportError(str(exc), write_attempted=True) from exc
                assert snapshot is not None

                allow_after_readback = frozenset({0x6C01, 0xC101}) - readback_epcs
                missing_after_readback = readback_epcs - set(snapshot.state.properties)
                if missing_after_readback:
                    missing_text = ", ".join(
                        f"0x{epc:04X}" for epc in sorted(missing_after_readback)
                    )
                    raise UnconfirmedWriteError(
                        "the fresh-connection 0xB008 readback omitted expected "
                        f"property {missing_text}"
                    )
                mismatches = expected.describe_mismatches(
                    snapshot.state,
                    allow_omitted_epcs=allow_after_readback,
                )
                if mismatches:
                    raise UnconfirmedWriteError(
                        "the fresh-connection 0xB008 readback did not confirm the "
                        f"written state: {', '.join(mismatches)}"
                    )
                return snapshot.state
            finally:
                await self._cleanup_transport(transport, notify_started=notify_started)

    async def async_read_snapshot(
        self, *, ble_device: Any | None = None
    ) -> AirConditionerSnapshot:
        """Subscribe, trigger, and return one complete confirmed snapshot."""

        async with self._lock:
            return await self._async_read_snapshot_unlocked(ble_device=ble_device)

    async def _async_read_snapshot_unlocked(
        self,
        *,
        ble_device: Any | None = None,
        expected_identity: Identity | None = None,
        context: str = "poll",
    ) -> AirConditionerSnapshot:
        """Subscribe, trigger, and return one complete confirmed snapshot."""

        self._cancel_linger_task()
        await self._close_active_session_unlocked()
        for attempt in range(2):
            try:
                session = await self._connect_and_read_initial_state(
                    ble_device=ble_device,
                    expected_identity=expected_identity,
                )
                break
            except GattTransportError as exc:
                if attempt == 0 and _is_missing_characteristic_error(exc):
                    _LOGGER.warning(
                        "PAPAGZ GATT service cache appears stale for %s during %s; "
                        "retrying once with fresh service discovery: %s",
                        self.address,
                        context,
                        exc,
                    )
                    self._refresh_services_cache = True
                    continue
                raise
            except (PapagzClientError, ProtocolError):
                raise
            except Exception as exc:
                _LOGGER.warning(
                    "PAPAGZ GATT failure for %s during %s setup: %s",
                    self.address,
                    context,
                    exc,
                )
                raise GattTransportError(
                    f"PAPAGZ GATT {context} failed for {self.address}: {exc}"
                ) from exc

        try:
            assert session.collection.identity is not None
            return AirConditionerSnapshot(
                address=self.address,
                identity=session.collection.identity,
                capabilities=session.capabilities,
                state=session.state,
                capability_payload=session.capability_payload,
            )
        finally:
            await self._cleanup_transport(session.transport, notify_started=True)
