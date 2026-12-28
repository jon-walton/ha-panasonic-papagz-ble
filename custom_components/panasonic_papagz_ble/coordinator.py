"""Per-entry coordinator for PAPAGZ confirmed state."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import timedelta
import logging
from typing import Any, Callable

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import AirConditionerSnapshot, PapagzClient, PapagzClientError
from .const import DEFAULT_BEEP_ON_COMMAND, DOMAIN
from .protocol import CommandIntent, HvacMode, Identity, ProtocolError, encode_command

_LOGGER = logging.getLogger(__name__)


class CommandValidationError(ValueError):
    """A command request cannot be encoded meaningfully."""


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
        expected_identity: Identity | None = None,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {address}",
            update_interval=timedelta(minutes=5),
        )
        self.address = address
        self.client = client or PapagzClient(address=address, hass=hass)
        self._command_coalesce_delay = command_coalesce_delay
        self._beep_on_command = beep_on_command
        self.identity = expected_identity
        self._expected_identity = expected_identity
        self._pending_intent = CommandIntent()
        self._pending_command_waiters: list[asyncio.Future[None]] = []
        self._command_patch_lock = asyncio.Lock()
        self._command_flush_task: asyncio.Task[None] | None = None
        self._transaction_lock = asyncio.Lock()
        self._consecutive_transaction_failures = 0
        self._pending_confirmation: CommandIntent | None = None
        self._latest_confirmed_snapshot: AirConditionerSnapshot | None = None
        self.initial_refresh_task: asyncio.Task[None] | None = None

    @property
    def available(self) -> bool:
        """Stay available through two transient failures, then recover on a read."""

        return self.data is not None and self._consecutive_transaction_failures < 3

    def _record_transaction_failure(self) -> None:
        self._consecutive_transaction_failures += 1
        if self._consecutive_transaction_failures == 3:
            _LOGGER.warning(
                "PAPAGZ %s is unavailable after three consecutive transaction failures",
                self.address,
            )
            update_listeners = getattr(self, "async_update_listeners", None)
            if callable(update_listeners):
                update_listeners()

    def _set_poll_interval_from_state(self, state: Any) -> None:
        interval = timedelta(seconds=60 if state.power else 300)
        update_interval = getattr(self, "async_set_update_interval", None)
        if callable(update_interval):
            update_interval(interval)
        else:
            self.update_interval = interval

    def _record_transaction_success(
        self, snapshot: AirConditionerSnapshot
    ) -> None:
        previous_failures = self._consecutive_transaction_failures
        self._consecutive_transaction_failures = 0
        self._latest_confirmed_snapshot = snapshot
        self.identity = snapshot.identity
        self._set_poll_interval_from_state(snapshot.state)
        if (
            self._pending_confirmation is not None
            and self._pending_confirmation.matches(snapshot.state)
        ):
            _LOGGER.info(
                "PAPAGZ %s reconciled an unconfirmed command from a later matching poll",
                self.address,
            )
            self._pending_confirmation = None
        if previous_failures:
            _LOGGER.info(
                "PAPAGZ %s successful recovery after %d consecutive transaction failure(s)",
                self.address,
                previous_failures,
            )

    async def async_write_command(self, intent: CommandIntent) -> None:
        """Merge this intent for 250 ms, then wait for one confirmed transaction."""

        loop = asyncio.get_running_loop()
        waiter: asyncio.Future[None] = loop.create_future()
        async with self._command_patch_lock:
            self._pending_intent = self._pending_intent.merged(
                power=intent.power,
                mode=intent.mode,
                target_temperature=intent.target_temperature,
            )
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
                    if (
                        patch.target_temperature is not None
                        and (patch.mode or confirmed_snapshot.state.mode)
                        == HvacMode.FAN_ONLY
                    ):
                        raise CommandValidationError(
                            "target temperature is not available in fan-only mode"
                        )
                    try:
                        frame = encode_command(
                            patch,
                            confirmed_target_temperature=(
                                confirmed_snapshot.state.target_temperature
                            ),
                            beep=(
                                self._beep_on_command()
                                if callable(self._beep_on_command)
                                else self._beep_on_command
                            ),
                        )
                    except ProtocolError as exc:
                        raise CommandValidationError(str(exc)) from exc
                    expected_temperature = (
                        int(patch.target_temperature)
                        if patch.target_temperature is not None
                        else None
                    )
                    try:
                        state = await self.client.async_write_command(
                            frame,
                            expected=CommandIntent(
                                power=patch.power,
                                mode=patch.mode,
                                target_temperature=expected_temperature,
                            ),
                        )
                    except Exception as exc:
                        self._record_transaction_failure()
                        if isinstance(exc, PapagzClientError) and exc.write_attempted:
                            self._pending_confirmation = CommandIntent(
                                power=patch.power,
                                mode=patch.mode,
                                target_temperature=patch.target_temperature,
                            )
                        raise
                    snapshot = replace(confirmed_snapshot, state=state)
                    self._pending_confirmation = None
                    self._record_transaction_success(snapshot)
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
                self._pending_command_waiters = []
                self._command_flush_task = None
            for waiter in waiters:
                if not waiter.done():
                    waiter.cancel()
            raise

    async def _async_update_data(self) -> AirConditionerSnapshot:
        """Read a fresh identity/capability/state snapshot from this unit."""

        try:
            async with self._transaction_lock:
                snapshot = await self.client.async_read_snapshot()
                if snapshot.capabilities.temperature_step != 1.0:
                    raise UpdateFailed(
                        "this air conditioner uses an unsupported fractional temperature step"
                    )
                if (
                    self._expected_identity is not None
                    and snapshot.identity.dev_id != self._expected_identity.dev_id
                ):
                    raise UpdateFailed(
                        "the BLE address resolved to a different PAPAGZ DevID; "
                        "leaving the entry unavailable"
                    )
                self._record_transaction_success(snapshot)
        except (OSError, TimeoutError, ProtocolError, PapagzClientError) as exc:
            self._record_transaction_failure()
            raise UpdateFailed(str(exc)) from exc
        except Exception as exc:
            # bleak-retry-connector exceptions do not share a portable base type.
            # They are still update failures rather than optimistic state.
            self._record_transaction_failure()
            raise UpdateFailed(f"PAPAGZ GATT transaction failed: {exc}") from exc
        return snapshot
