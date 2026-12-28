"""Per-entry coordinator for PAPAGZ confirmed state."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import timedelta
from enum import StrEnum
import logging
from typing import Any, Callable

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import AirConditionerSnapshot, PapagzClient, PapagzClientError
from .config_entry import snapshot_entry_data
from .const import DEFAULT_BEEP_ON_COMMAND, DOMAIN
from .discovery import async_discover_papagz
from .protocol import (
    CommandIntent,
    FanMode,
    HvacMode,
    Identity,
    PresetMode,
    ProtocolError,
    encode_command,
)

_LOGGER = logging.getLogger(__name__)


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
        self._discovery_factory = discovery_factory or (
            lambda: async_discover_papagz(hass)
        )
        self.client = client or self._client_factory(address=address, hass=hass)
        self._rescan_task: asyncio.Task[None] | None = None
        self._command_coalesce_delay = command_coalesce_delay
        self._beep_on_command = beep_on_command
        self._protocol_diagnostics_enabled = protocol_diagnostics_enabled
        self._seen_protocol_values: set[tuple[int, bytes]] = set()
        self._last_command_confirmation: CommandConfirmation | None = None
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
                continue
            self._seen_protocol_values.add(observation)
            _LOGGER.debug(
                "PAPAGZ protocol diagnostics for entry %s observed novel EPC 0x%04X=%s",
                entry_id,
                epc,
                value.hex().upper(),
            )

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
    ) -> AirConditionerSnapshot:
        previous_failures = self._consecutive_transaction_failures
        self._consecutive_transaction_failures = 0
        previous_snapshot = self._latest_confirmed_snapshot or self.data
        previous_state = previous_snapshot.state if previous_snapshot else None
        snapshot = replace(
            snapshot,
            state=snapshot.state.with_retained_preset_bits(previous_state),
        )
        self._latest_confirmed_snapshot = snapshot
        self.identity = snapshot.identity
        self._log_novel_protocol_values(snapshot)
        self._set_poll_interval_from_state(snapshot.state)
        if (
            self._pending_confirmation is not None
            and self._pending_confirmation.matches(snapshot.state)
        ):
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
        if previous_failures:
            _LOGGER.info(
                "PAPAGZ %s successful recovery after %d consecutive transaction failure(s)",
                self.address,
                previous_failures,
            )
        return snapshot

    async def async_write_command(self, intent: CommandIntent) -> None:
        """Merge this intent for 250 ms, then wait for one confirmed transaction."""

        loop = asyncio.get_running_loop()
        waiter: asyncio.Future[None] = loop.create_future()
        async with self._command_patch_lock:
            self._pending_intent = self._pending_intent.merged(
                power=intent.power,
                mode=intent.mode,
                target_temperature=intent.target_temperature,
                fan=intent.fan,
                vertical_vane=intent.vertical_vane,
                horizontal_vane=intent.horizontal_vane,
                preset=intent.preset,
                nanoe=intent.nanoe,
                alone_nanoe=intent.alone_nanoe,
                illumination=intent.illumination,
                aux_heat=intent.aux_heat,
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
                    if patch.nanoe is not None and not (
                        confirmed_snapshot.capabilities.supports_nanoe
                    ):
                        raise CommandValidationError("nanoeX is not supported")
                    if (
                        patch.nanoe
                        and not confirmed_snapshot.state.alone_nanoe
                        and (
                            patch.mode == HvacMode.FAN_ONLY
                            or (
                                confirmed_snapshot.state.power
                                and patch.mode is None
                                and confirmed_snapshot.state.mode
                                == HvacMode.FAN_ONLY
                            )
                        )
                    ):
                        raise CommandValidationError(
                            "nanoeX activation is not supported in ordinary "
                            "fan-only operation"
                        )
                    if patch.illumination is not None and not (
                        confirmed_snapshot.capabilities.supports_illumination
                    ):
                        raise CommandValidationError(
                            "panel illumination is not supported"
                        )
                    if patch.aux_heat is not None:
                        if not confirmed_snapshot.capabilities.supports_aux_heat:
                            raise CommandValidationError(
                                "Auxiliary Heat is not supported"
                            )
                        ordinary_nanoe_exit = any(
                            (
                                patch.mode is not None,
                                patch.target_temperature is not None,
                                patch.fan is not None,
                                patch.preset is not None,
                            )
                        )
                        requested_mode = patch.mode or confirmed_snapshot.state.mode
                        if patch.preset == PresetMode.MOIST_COOL:
                            requested_mode = HvacMode.COOL
                        if (
                            patch.nanoe is not None
                            and not ordinary_nanoe_exit
                            and (
                                confirmed_snapshot.state.alone_nanoe
                                or not confirmed_snapshot.state.power
                            )
                        ):
                            requested_mode = HvacMode.FAN_ONLY
                        if (
                            not confirmed_snapshot.state.power
                            or requested_mode != HvacMode.HEAT
                        ):
                            raise CommandValidationError(
                                "Auxiliary Heat requires confirmed Heat mode with power on"
                            )
                    if patch.preset == PresetMode.BOOST and (
                        not confirmed_snapshot.state.power
                        or confirmed_snapshot.state.mode
                        not in (HvacMode.COOL, HvacMode.HEAT)
                    ):
                        raise CommandValidationError(
                            "boost requires the air conditioner to be confirmed active "
                            "in Cool or Heat mode"
                        )
                    if patch.preset is not None and patch.preset not in (
                        confirmed_snapshot.capabilities.preset_modes_for_mode(
                            confirmed_snapshot.state.mode
                        )
                    ):
                        raise CommandValidationError(
                            f"unsupported preset mode: {patch.preset.value!r}"
                        )
                    if (
                        patch.preset == PresetMode.SLEEP
                        and confirmed_snapshot.state.mode == HvacMode.FAN_ONLY
                    ):
                        raise CommandValidationError(
                            "sleep is not supported in fan-only operation"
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
                            confirmed_power=confirmed_snapshot.state.power,
                            confirmed_mode=confirmed_snapshot.state.mode,
                            confirmed_target_temperature=(
                                confirmed_snapshot.state.target_temperature
                            ),
                            confirmed_alone_nanoe=(
                                confirmed_snapshot.state.alone_nanoe
                            ),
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
                    expected_mode = patch.mode
                    expected_temperature = (
                        int(patch.target_temperature)
                        if patch.target_temperature is not None
                        else None
                    )
                    expected_fan = patch.fan
                    expected_illumination = patch.illumination
                    expected_nanoe = patch.nanoe
                    expected_alone_nanoe = (
                        False
                        if patch.mode is not None or patch.preset is not None
                        else None
                    )
                    if patch.mode == HvacMode.FAN_ONLY:
                        expected_nanoe = False
                    expected_power = patch.power
                    if patch.nanoe is not None:
                        standalone = bool(confirmed_snapshot.state.alone_nanoe)
                        ordinary_nanoe_exit = any(
                            (
                                patch.mode is not None,
                                patch.target_temperature is not None,
                                patch.fan is not None,
                                patch.preset is not None,
                            )
                        )
                        standalone_request = not ordinary_nanoe_exit and (
                            standalone
                            or (not confirmed_snapshot.state.power and patch.nanoe)
                        )
                        if standalone_request:
                            expected_power = not (
                                standalone and patch.nanoe is False
                            )
                            expected_mode = HvacMode.FAN_ONLY
                            expected_nanoe = True
                            expected_alone_nanoe = True
                        else:
                            expected_power = True
                            expected_mode = patch.mode or confirmed_snapshot.state.mode
                            if patch.target_temperature is None:
                                expected_temperature = int(
                                    confirmed_snapshot.state.target_temperature
                                )
                            expected_alone_nanoe = False
                    if patch.preset == PresetMode.BOOST:
                        expected_mode = patch.mode or confirmed_snapshot.state.mode
                        expected_temperature = int(
                            patch.target_temperature
                            if patch.target_temperature is not None
                            else confirmed_snapshot.state.target_temperature
                        )
                    elif patch.preset == PresetMode.MOIST_COOL:
                        expected_mode = HvacMode.COOL
                        expected_temperature = int(
                            patch.target_temperature
                            if patch.target_temperature is not None
                            else confirmed_snapshot.state.target_temperature
                        )
                    elif patch.preset == PresetMode.SLEEP:
                        expected_mode = patch.mode or confirmed_snapshot.state.mode
                        expected_temperature = int(
                            patch.target_temperature
                            if patch.target_temperature is not None
                            else confirmed_snapshot.state.target_temperature
                        )
                        expected_fan = patch.fan or FanMode.QUIET
                        expected_illumination = False
                    elif patch.preset == PresetMode.NONE:
                        expected_mode = patch.mode or confirmed_snapshot.state.mode
                        expected_temperature = int(
                            patch.target_temperature
                            if patch.target_temperature is not None
                            else confirmed_snapshot.state.target_temperature
                        )
                    if patch.aux_heat is not None:
                        expected_mode = patch.mode or confirmed_snapshot.state.mode
                    if expected_power is None and (
                        patch.preset == PresetMode.NONE
                        or patch.vertical_vane is not None
                        or patch.horizontal_vane is not None
                        or patch.illumination is not None
                        or patch.aux_heat is not None
                    ):
                        expected_power = confirmed_snapshot.state.power
                    expected_aux_heat = patch.aux_heat
                    resulting_mode = patch.mode or confirmed_snapshot.state.mode
                    if patch.preset == PresetMode.MOIST_COOL:
                        resulting_mode = HvacMode.COOL
                    if (
                        expected_aux_heat is None
                        and resulting_mode == HvacMode.HEAT
                        and patch.preset
                        not in (PresetMode.BOOST, PresetMode.MOIST_COOL)
                    ):
                        expected_aux_heat = confirmed_snapshot.state.aux_heat
                    expected_intent = CommandIntent(
                        power=expected_power,
                        mode=expected_mode,
                        target_temperature=expected_temperature,
                        fan=expected_fan,
                        vertical_vane=patch.vertical_vane,
                        horizontal_vane=patch.horizontal_vane,
                        preset=patch.preset,
                        nanoe=expected_nanoe,
                        alone_nanoe=expected_alone_nanoe,
                        illumination=expected_illumination,
                        aux_heat=expected_aux_heat,
                    )
                    try:
                        state = await self.client.async_write_command(
                            frame,
                            expected=expected_intent,
                        )
                    except Exception as exc:
                        self._record_transaction_failure()
                        write_attempted = bool(
                            isinstance(exc, PapagzClientError) and exc.write_attempted
                        )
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
                self._pending_command_waiters = []
                self._command_flush_task = None
            for waiter in waiters:
                if not waiter.done():
                    waiter.cancel()
            raise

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
                        ble_device=device,
                    )
                    try:
                        snapshot = await candidate_client.async_read_snapshot()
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
                    self.address = address
                    self.client = candidate_client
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
                snapshot = self._record_transaction_success(snapshot)
        except (OSError, TimeoutError, ProtocolError, PapagzClientError) as exc:
            self._record_transaction_failure()
            raise UpdateFailed(str(exc)) from exc
        except Exception as exc:
            # bleak-retry-connector exceptions do not share a portable base type.
            # They are still update failures rather than optimistic state.
            self._record_transaction_failure()
            raise UpdateFailed(f"PAPAGZ GATT transaction failed: {exc}") from exc
        return snapshot
