"""Per-entry coordinator for PAPAGZ confirmed state."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import timedelta
from enum import StrEnum
import logging
from typing import Any, Callable

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import (
    AirConditionerSnapshot,
    IdentityMismatchError,
    PapagzClient,
    PapagzClientError,
    UnconfirmedWriteError,
    UnsupportedTemperatureStepError,
    validate_route,
)
from .config_entry import snapshot_entry_data
from .const import DEFAULT_BEEP_ON_COMMAND, DOMAIN
from .discovery import async_discover_papagz
from .protocol import (
    CommandIntent,
    Identity,
    OptionalSwitchState,
    ProtocolError,
    plan_command,
)

_LOGGER = logging.getLogger(__name__)
MAX_SEEN_PROTOCOL_VALUES = 256


def _build_optional_state_store(hass: Any, entry_id: str) -> Any:
    from homeassistant.helpers.storage import Store

    return Store(hass, 1, f"{DOMAIN}.{entry_id}", atomic_writes=True)


async def async_remove_optional_state_store(hass: Any, entry_id: str) -> None:
    """Remove any persisted optional switch state for a deleted config entry."""

    if hass is None or not entry_id:
        return
    store = _build_optional_state_store(hass, entry_id)
    try:
        await store.async_remove()
    except Exception as exc:
        _LOGGER.warning(
            "PAPAGZ %s failed removing persisted optional state: %s",
            entry_id,
            exc,
        )


class CommandValidationError(ValueError):
    """A command request cannot be encoded meaningfully."""


class RescanError(RuntimeError):
    """A recovery rescan did not establish a safe replacement route."""


class CommandConfirmationStatus(StrEnum):
    """Stable outcomes for an attempted command confirmation."""

    CONFIRMED = "confirmed"
    CONFIRMED_BY_LATER_POLL = "confirmed_by_later_poll"
    REJECTED = "rejected"
    UNCONFIRMED = "unconfirmed"
    FAILED = "failed"


def _intent_details(intent: CommandIntent) -> dict[str, Any]:
    details: dict[str, Any] = {}
    if intent.power is not None:
        details["power"] = intent.power
    if intent.mode is not None:
        details["mode"] = str(intent.mode)
    if intent.target_temperature is not None:
        details["target_temperature"] = intent.target_temperature
    if intent.fan is not None:
        details["fan"] = str(intent.fan)
    if intent.vertical_vane is not None:
        details["vertical_vane"] = str(intent.vertical_vane)
    if intent.horizontal_vane is not None:
        details["horizontal_vane"] = str(intent.horizontal_vane)
    if intent.preset is not None:
        details["preset"] = str(intent.preset)
    if intent.nanoe is not None:
        details["nanoe"] = intent.nanoe
    if intent.alone_nanoe is not None:
        details["alone_nanoe"] = intent.alone_nanoe
    if intent.illumination is not None:
        details["illumination"] = intent.illumination
    if intent.aux_heat is not None:
        details["aux_heat"] = intent.aux_heat
    if intent.self_clean is not None:
        details["self_clean"] = intent.self_clean
    if intent.timer_on_enabled is not None:
        details["timer_on_enabled"] = intent.timer_on_enabled
    if intent.timer_on_minutes is not None:
        details["timer_on_minutes"] = intent.timer_on_minutes
    if intent.timer_off_enabled is not None:
        details["timer_off_enabled"] = intent.timer_off_enabled
    if intent.timer_off_minutes is not None:
        details["timer_off_minutes"] = intent.timer_off_minutes
    return details


@dataclass(frozen=True)
class CommandConfirmation:
    """Immutable typed result of the latest command transaction."""

    status: CommandConfirmationStatus
    write_attempted: bool
    expected: CommandIntent

    def as_diagnostics(self) -> dict[str, Any]:
        """Return a detached JSON-safe representation."""

        return {
            "status": str(self.status),
            "write_attempted": self.write_attempted,
            "expected": _intent_details(self.expected),
        }


class PAPAGZCoordinator(DataUpdateCoordinator[AirConditionerSnapshot]):
    """Own one client, lock, and confirmed state for one config entry."""

    def __init__(
        self,
        hass: Any,
        address: str,
        *,
        client: PapagzClient | None = None,
        command_coalesce_delay: float = 0.25,
        beep_on_command: bool | Callable[[], bool] = DEFAULT_BEEP_ON_COMMAND,
        protocol_diagnostics_enabled: bool | Callable[[], bool] = False,
        expected_identity: Identity | None = None,
        config_entry: Any | None = None,
        discovery_factory: Callable[[], Any] | None = None,
        client_factory: Callable[..., PapagzClient] | None = None,
        session_linger_seconds: float = 0.0,
        disconnect_cooldown: float = 0.0,
        command_setup_attempts: int = 2,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {address}",
            update_interval=timedelta(minutes=5),
        )
        self.address = address
        self._hass = hass
        self._config_entry = config_entry
        self._client_factory = client_factory or PapagzClient
        self._session_linger_seconds = session_linger_seconds
        self._disconnect_cooldown = disconnect_cooldown
        self._command_setup_attempts = command_setup_attempts
        self._discovery_factory = discovery_factory or (
            lambda: async_discover_papagz(hass)
        )
        self.client = client or self._client_factory(
            address=address,
            hass=hass,
            expected_identity=expected_identity,
            session_linger_seconds=session_linger_seconds,
            disconnect_cooldown=disconnect_cooldown,
            command_setup_attempts=command_setup_attempts,
        )
        self._rescan_task: asyncio.Task[None] | None = None
        self._command_coalesce_delay = command_coalesce_delay
        self._beep_on_command = beep_on_command
        self._protocol_diagnostics_enabled = protocol_diagnostics_enabled
        self._seen_protocol_values: OrderedDict[tuple[int, bytes], None] = OrderedDict()
        self._last_command_confirmation: CommandConfirmation | None = None
        self.identity = expected_identity
        self._expected_identity = expected_identity
        self._pending_intent = CommandIntent()
        self._pending_command_waiters: list[asyncio.Future[None]] = []
        self._command_patch_lock = asyncio.Lock()
        self._command_flush_task: asyncio.Task[None] | None = None
        self._transaction_lock = asyncio.Lock()
        self._consecutive_transaction_failures = 0
        self._last_failure_reason: str | None = None
        self._pending_confirmation: CommandIntent | None = None
        self._latest_confirmed_snapshot: AirConditionerSnapshot | None = None
        self._restored_optional_state: OptionalSwitchState | None = None
        self._stop_unsubscriber: Callable[[], None] | None = None
        self._shutdown_lock = asyncio.Lock()
        self._shutdown_completed = False
        self.initial_refresh_task: asyncio.Task[None] | None = None
        self._deferred_entity_unsubscribers: list[Callable[[], None]] = []

    @property
    def available(self) -> bool:
        """Stay available through two transient failures, then recover on a read."""

        return self.data is not None and self._consecutive_transaction_failures < 3

    @property
    def latest_confirmed_snapshot(self) -> AirConditionerSnapshot | None:
        """Return the latest successful identity/capability/state snapshot."""

        return self._latest_confirmed_snapshot

    @property
    def last_command_confirmation(self) -> CommandConfirmation | None:
        """Return the immutable latest command-confirmation result."""

        return self._last_command_confirmation

    def _is_protocol_diagnostics_enabled(self) -> bool:
        value = self._protocol_diagnostics_enabled
        return bool(value() if callable(value) else value)

    def _record_command_confirmation(
        self,
        status: CommandConfirmationStatus,
        intent: CommandIntent,
        *,
        write_attempted: bool,
    ) -> None:
        self._last_command_confirmation = CommandConfirmation(
            status=status,
            write_attempted=write_attempted,
            expected=intent,
        )

    def _log_novel_protocol_values(self, snapshot: AirConditionerSnapshot) -> None:
        if not self._is_protocol_diagnostics_enabled():
            return
        entry_id = getattr(self._config_entry, "entry_id", None) or "unconfigured"
        for epc, value in snapshot.state.properties.items():
            observation = (epc, value)
            if observation in self._seen_protocol_values:
                self._seen_protocol_values.move_to_end(observation)
                continue
            self._seen_protocol_values[observation] = None
            while len(self._seen_protocol_values) > MAX_SEEN_PROTOCOL_VALUES:
                self._seen_protocol_values.popitem(last=False)
            _LOGGER.debug(
                "PAPAGZ protocol diagnostics for entry %s observed novel EPC 0x%04X=%s",
                entry_id,
                epc,
                value.hex().upper(),
            )

    @staticmethod
    def _state_summary(state: Any) -> str:
        parts = [
            f"power={state.power}",
            f"mode={state.mode}",
            f"temp={state.target_temperature}",
            f"fan={state.fan}",
            f"error={state.error_code}",
        ]
        if state.preset_mode and str(state.preset_mode) != "none":
            parts.append(f"preset={state.preset_mode}")
        if state.self_clean:
            parts.append("self_clean=True")
        return ", ".join(parts)

    def _record_permanent_transaction_failure(
        self, exc: Exception | None = None
    ) -> None:
        """Make deterministic route/protocol failures immediately unavailable."""

        reason = str(exc) if exc is not None else None
        self._last_failure_reason = reason
        was_available = self.available
        self._consecutive_transaction_failures = max(
            3, self._consecutive_transaction_failures
        )
        if was_available:
            _LOGGER.warning(
                "PAPAGZ %s is unavailable after a deterministic route or capability failure%s",
                self.address,
                f": {reason}" if reason else "",
            )
            update_listeners = getattr(self, "async_update_listeners", None)
            if callable(update_listeners):
                update_listeners()

    def _record_transaction_failure(self, exc: Exception | None = None) -> None:
        self._consecutive_transaction_failures += 1
        reason = str(exc) if exc is not None else None
        if self._consecutive_transaction_failures < 3:
            _LOGGER.warning(
                "PAPAGZ %s transaction failure (%d/3)%s",
                self.address,
                self._consecutive_transaction_failures,
                f": {reason}" if reason else "",
            )
        elif self._consecutive_transaction_failures == 3:
            _LOGGER.warning(
                "PAPAGZ %s is unavailable after three consecutive transaction failures%s",
                self.address,
                f" (latest: {reason})" if reason else "",
            )
            update_listeners = getattr(self, "async_update_listeners", None)
            if callable(update_listeners):
                update_listeners()
        elif reason and reason != self._last_failure_reason:
            _LOGGER.warning(
                "PAPAGZ %s failure mode changed while unavailable (attempt %d): %s",
                self.address,
                self._consecutive_transaction_failures,
                reason,
            )
        self._last_failure_reason = reason

    def _set_poll_interval_from_state(self, state: Any) -> None:
        interval = timedelta(seconds=60 if state.power else 300)
        update_interval = getattr(self, "async_set_update_interval", None)
        if callable(update_interval):
            update_interval(interval)
        else:
            self.update_interval = interval

    def _record_transaction_success(
        self, snapshot: AirConditionerSnapshot, *, from_poll: bool = False
    ) -> AirConditionerSnapshot:
        previous_failures = self._consecutive_transaction_failures
        self._consecutive_transaction_failures = 0
        self._last_failure_reason = None
        previous_snapshot = self._latest_confirmed_snapshot or self.data
        previous_state = previous_snapshot.state if previous_snapshot else None
        retained_state = snapshot.state.with_retained_optional_state(previous_state)
        if self._restored_optional_state is not None:
            retained_state = retained_state.with_restored_optional_state(
                self._restored_optional_state
            )
            self._restored_optional_state = None
        snapshot = replace(snapshot, state=retained_state)
        self._latest_confirmed_snapshot = snapshot
        self.identity = snapshot.identity
        self._log_novel_protocol_values(snapshot)
        self._set_poll_interval_from_state(snapshot.state)
        reconciled_pending = False
        if self._pending_confirmation is not None:
            if self._pending_confirmation.matches(snapshot.state):
                reconciled_pending = True
                self._record_command_confirmation(
                    CommandConfirmationStatus.CONFIRMED_BY_LATER_POLL,
                    self._pending_confirmation,
                    write_attempted=True,
                )
                _LOGGER.info(
                    "PAPAGZ %s reconciled an unconfirmed command from a later matching poll",
                    self.address,
                )
            self._pending_confirmation = None
        if previous_failures >= 3:
            _LOGGER.warning(
                "PAPAGZ %s successful recovery after %d consecutive transaction failure(s) (%s)",
                self.address,
                previous_failures,
                self._state_summary(snapshot.state),
            )
        elif previous_failures:
            _LOGGER.info(
                "PAPAGZ %s successful recovery after %d consecutive transaction failure(s)",
                self.address,
                previous_failures,
            )
        elif (
            from_poll
            and not reconciled_pending
            and previous_state is not None
            and self._state_summary(previous_state)
            != self._state_summary(snapshot.state)
        ):
            _LOGGER.info(
                "PAPAGZ %s state changed externally on poll: %s -> %s",
                self.address,
                self._state_summary(previous_state),
                self._state_summary(snapshot.state),
            )
        return snapshot

    async def async_write_command(self, intent: CommandIntent) -> None:
        """Merge this intent for 250 ms, then wait for one confirmed transaction."""

        loop = asyncio.get_running_loop()
        waiter: asyncio.Future[None] = loop.create_future()
        async with self._command_patch_lock:
            self._pending_intent = self._pending_intent.merged(intent)
            self._pending_command_waiters.append(waiter)
            if self._command_flush_task is None:
                self._command_flush_task = asyncio.create_task(
                    self._async_flush_command_patch()
                )
        await waiter

    async def _async_flush_command_patch(self) -> None:
        """Execute the final patch and release every service call waiting on it."""

        waiters: list[asyncio.Future[None]] = []
        try:
            await asyncio.sleep(self._command_coalesce_delay)
            async with self._command_patch_lock:
                patch = self._pending_intent
                waiters = self._pending_command_waiters
                self._pending_intent = CommandIntent()
                self._pending_command_waiters = []
                self._command_flush_task = None

            try:
                if (
                    (self._latest_confirmed_snapshot or self.data) is None
                    and self.initial_refresh_task is not None
                ):
                    await self.initial_refresh_task
                async with self._transaction_lock:
                    confirmed_snapshot = self._latest_confirmed_snapshot or self.data
                    if confirmed_snapshot is None:
                        raise CommandValidationError(
                            "confirmed state is not available yet"
                        )
                    try:
                        planned = plan_command(
                            patch,
                            confirmed_state=confirmed_snapshot.state,
                            capabilities=confirmed_snapshot.capabilities,
                            beep=(
                                self._beep_on_command()
                                if callable(self._beep_on_command)
                                else self._beep_on_command
                            ),
                        )
                    except ProtocolError as exc:
                        self._record_command_confirmation(
                            CommandConfirmationStatus.REJECTED,
                            patch,
                            write_attempted=False,
                        )
                        raise CommandValidationError(str(exc)) from exc
                    frame = planned.frame
                    expected_intent = planned.expected
                    try:
                        state = await self.client.async_write_command(
                            frame,
                            expected=expected_intent,
                            expected_identity=self._expected_identity,
                            readback_epcs=planned.readback_epcs,
                        )
                    except Exception as exc:
                        write_attempted = bool(
                            isinstance(exc, PapagzClientError) and exc.write_attempted
                        )
                        if isinstance(
                            exc,
                            (IdentityMismatchError, UnsupportedTemperatureStepError),
                        ):
                            self._record_permanent_transaction_failure(exc)
                        elif not isinstance(exc, UnconfirmedWriteError):
                            self._record_transaction_failure(exc)
                        self._record_command_confirmation(
                            (
                                CommandConfirmationStatus.UNCONFIRMED
                                if write_attempted
                                else CommandConfirmationStatus.FAILED
                            ),
                            patch,
                            write_attempted=write_attempted,
                        )
                        if write_attempted:
                            self._pending_confirmation = expected_intent
                        raise
                    snapshot = replace(confirmed_snapshot, state=state)
                    self._pending_confirmation = None
                    self._record_command_confirmation(
                        CommandConfirmationStatus.CONFIRMED,
                        patch,
                        write_attempted=True,
                    )
                    snapshot = self._record_transaction_success(snapshot)
                    self.async_set_updated_data(snapshot)
            except Exception as exc:
                for waiter in waiters:
                    if not waiter.done():
                        waiter.set_exception(exc)
            else:
                for waiter in waiters:
                    if not waiter.done():
                        waiter.set_result(None)
        except asyncio.CancelledError:
            # A coordinator shutdown must not leave service calls blocked forever.
            async with self._command_patch_lock:
                if not waiters:
                    waiters = self._pending_command_waiters
                self._pending_intent = CommandIntent()
                self._pending_command_waiters = []
                self._command_flush_task = None
            for waiter in waiters:
                if not waiter.done():
                    waiter.cancel()
            raise

    async def async_shutdown(self) -> None:
        """Stop refresh timers, background tasks, and pending coalesced intents."""

        async with self._shutdown_lock:
            if self._shutdown_completed:
                return
            self._shutdown_completed = True

            self._clear_stop_unsubscriber(call=True)
            for remove_listener in list(self._deferred_entity_unsubscribers):
                remove_listener()
            self._deferred_entity_unsubscribers.clear()

            super_shutdown = getattr(super(), "async_shutdown", None)
            if callable(super_shutdown):
                await super_shutdown()

            tasks_to_cancel: list[asyncio.Task[Any]] = []
            for task in (
                self.initial_refresh_task,
                self._command_flush_task,
                self._rescan_task,
            ):
                if task is not None and not task.done():
                    task.cancel()
                    tasks_to_cancel.append(task)

            # Persist optional state before awaiting BLE teardown, which may take up to 10s.
            await self.async_save_optional_state()

            if tasks_to_cancel:
                await asyncio.gather(*tasks_to_cancel, return_exceptions=True)

            async with self._command_patch_lock:
                waiters = self._pending_command_waiters
                self._pending_intent = CommandIntent()
                self._pending_command_waiters = []
                self._command_flush_task = None
            for waiter in waiters:
                if not waiter.done():
                    waiter.cancel()
            self._rescan_task = None
            close_client = getattr(self.client, "async_close", None)
            if callable(close_client):
                await close_client()

    def _optional_state_store(self) -> Any | None:
        if self._hass is None or self._config_entry is None:
            return None
        entry_id = getattr(self._config_entry, "entry_id", None)
        if not entry_id:
            return None
        return _build_optional_state_store(self._hass, entry_id)

    async def async_load_optional_state(self) -> None:
        """Load pre-restart optional state without removing storage yet."""

        store = self._optional_state_store()
        if store is None:
            return
        try:
            raw = await store.async_load()
        except Exception as exc:  # corrupted storage must never block setup
            _LOGGER.warning(
                "PAPAGZ %s failed loading persisted optional state: %s",
                self.address,
                exc,
            )
            return
        self._restored_optional_state = OptionalSwitchState.from_dict(raw)

    async def async_clear_optional_state_store(self) -> None:
        """Clear persisted optional state after entry setup has succeeded."""

        store = self._optional_state_store()
        if store is None:
            return
        try:
            await store.async_remove()
        except Exception as exc:
            _LOGGER.warning(
                "PAPAGZ %s failed clearing persisted optional state: %s",
                self.address,
                exc,
            )

    async def async_save_optional_state(self) -> None:
        """Persist confirmed or retained optional state for restart recovery."""

        store = self._optional_state_store()
        if store is None:
            return
        snapshot = self._latest_confirmed_snapshot or self.data
        if snapshot is not None:
            optional = OptionalSwitchState.from_confirmed_state(snapshot.state)
        else:
            optional = self._restored_optional_state
        payload = optional.to_dict() if optional is not None else {}
        if not payload:
            return
        try:
            await store.async_save(payload)
        except Exception as exc:
            _LOGGER.warning(
                "PAPAGZ %s failed saving optional state before shutdown: %s",
                self.address,
                exc,
            )

    def register_stop_unsubscriber(self, unsubscriber: Callable[[], None]) -> None:
        """Track the Home Assistant stop listener so unload removes it cleanly."""

        self._stop_unsubscriber = unsubscriber

    def _clear_stop_unsubscriber(self, *, call: bool) -> None:
        unsubscriber = self._stop_unsubscriber
        self._stop_unsubscriber = None
        if call and unsubscriber is not None:
            try:
                unsubscriber()
            except ValueError:
                pass

    def clear_stop_unsubscriber(self) -> None:
        """Forget the one-shot stop listener after it has fired."""

        self._clear_stop_unsubscriber(call=False)

    def register_deferred_listener(
        self, remove_listener: Callable[[], None]
    ) -> Callable[[], None]:
        """Track a deferred-entity listener so shutdown can unregister it."""

        def remove() -> None:
            if remove in self._deferred_entity_unsubscribers:
                self._deferred_entity_unsubscribers.remove(remove)
            remove_listener()

        self._deferred_entity_unsubscribers.append(remove)
        return remove

    async def async_rescan(self) -> None:
        """Coalesce manual reconnect requests onto one read-only rescan."""

        task = self._rescan_task
        if task is None or task.done():
            task = asyncio.create_task(self._async_rescan())
            self._rescan_task = task
        try:
            await asyncio.shield(task)
        finally:
            if task.done() and self._rescan_task is task:
                self._rescan_task = None

    async def _async_rescan(self) -> None:
        """Discover, validate, and atomically commit a matching BLE route."""

        expected = self._expected_identity
        if expected is None:
            raise RescanError("the config entry has no expected PAPAGZ DevID")
        if self._config_entry is None or self._hass is None:
            raise RescanError("the PAPAGZ config entry is not available for recovery")

        async with self._transaction_lock:
            saw_candidate = False
            saw_mismatch = False
            candidate_errors: list[str] = []
            discovery = self._discovery_factory()
            try:
                async for advertisement in discovery:
                    address = getattr(advertisement, "address", None)
                    device = getattr(advertisement, "device", None)
                    if not address or not getattr(advertisement, "connectable", True):
                        continue
                    saw_candidate = True
                    candidate_client = self._client_factory(
                        address=address,
                        hass=self._hass,
                        expected_identity=expected,
                        session_linger_seconds=self._session_linger_seconds,
                        disconnect_cooldown=self._disconnect_cooldown,
                        command_setup_attempts=self._command_setup_attempts,
                    )
                    try:
                        snapshot = await candidate_client.async_read_snapshot(
                            ble_device=device
                        )
                    except IdentityMismatchError as exc:
                        saw_mismatch = True
                        candidate_errors.append(f"{address}: {exc}")
                        continue
                    except Exception as exc:
                        candidate_errors.append(f"{address}: {exc}")
                        continue
                    if snapshot.identity.dev_id != expected.dev_id:
                        saw_mismatch = True
                        candidate_errors.append(
                            f"{address} reported {snapshot.identity.dev_id}"
                        )
                        continue
                    if snapshot.capabilities.temperature_step != 1.0:
                        candidate_errors.append(
                            f"{address} uses an unsupported fractional temperature step"
                        )
                        continue

                    data = dict(self._config_entry.data)
                    data.update(snapshot_entry_data(address, snapshot))
                    self._hass.config_entries.async_update_entry(
                        self._config_entry,
                        data=data,
                    )
                    old_client = self.client
                    self.address = address
                    self.client = candidate_client
                    close_old = getattr(old_client, "async_close", None)
                    if callable(close_old):
                        await close_old()
                    snapshot = self._record_transaction_success(snapshot)
                    self.async_set_updated_data(snapshot)
                    _LOGGER.info(
                        "PAPAGZ %s recovered at newly discovered BLE route %s",
                        expected.dev_id,
                        address,
                    )
                    return
            finally:
                close = getattr(discovery, "aclose", None)
                if close is not None:
                    await close()

        details = "; ".join(candidate_errors)
        if saw_mismatch:
            raise RescanError(
                "fresh BLE discovery resolved a different PAPAGZ DevID; "
                f"expected {expected.dev_id}"
                + (f" ({details})" if details else "")
            )
        if saw_candidate:
            raise RescanError(
                "no discovered PAPAGZ route supplied a complete B1 DevID and A1 "
                "confirmed-state snapshot"
                + (f" ({details})" if details else "")
            )
        raise RescanError(
            "no fresh connectable PAPAGZ advertisements were found during the rescan"
        )

    async def _async_update_data(self) -> AirConditionerSnapshot:
        """Read a fresh identity/capability/state snapshot from this unit."""

        try:
            async with self._transaction_lock:
                snapshot = await self.client.async_read_snapshot()
                validate_route(
                    identity=snapshot.identity,
                    capabilities=snapshot.capabilities,
                    expected_identity=self._expected_identity,
                )
                snapshot = self._record_transaction_success(snapshot, from_poll=True)
        except (IdentityMismatchError, UnsupportedTemperatureStepError) as exc:
            self._record_permanent_transaction_failure(exc)
            raise UpdateFailed(str(exc)) from None
        except (OSError, TimeoutError, ProtocolError, PapagzClientError) as exc:
            self._record_transaction_failure(exc)
            raise UpdateFailed(str(exc)) from exc
        except Exception as exc:
            # bleak-retry-connector exceptions do not share a portable base type.
            # They are still update failures rather than optimistic state.
            self._record_transaction_failure(exc)
            raise UpdateFailed(f"PAPAGZ GATT transaction failed: {exc}") from exc
        return snapshot
