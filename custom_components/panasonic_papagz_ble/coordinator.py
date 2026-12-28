"""Per-entry coordinator for PAPAGZ confirmed state."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
import logging
from typing import Any

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import AirConditionerSnapshot, PapagzClient
from .const import DOMAIN
from .protocol import HvacMode, ProtocolError, encode_command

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
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {address}",
            update_interval=timedelta(minutes=5),
        )
        self.address = address
        self.client = client or PapagzClient(address=address, hass=hass)

    async def async_write_command(
        self,
        *,
        power: bool | None = None,
        mode: HvacMode | None = None,
        target_temperature: int | float | None = None,
    ) -> None:
        """Write one confirmed command and replace only confirmed state."""

        try:
            frame = encode_command(
                power=power,
                mode=mode,
                target_temperature=target_temperature,
                beep=True,
            )
        except ProtocolError as exc:
            raise CommandValidationError(str(exc)) from exc
        expected_power = power
        if mode is not None or target_temperature is not None:
            expected_power = True
        expected_temperature = (
            int(target_temperature) if target_temperature is not None else None
        )
        state = await self.client.async_write_command(
            frame,
            expected_power=expected_power,
            expected_mode=mode,
            expected_temperature=expected_temperature,
        )
        self.async_set_updated_data(replace(self.data, state=state))

    async def _async_update_data(self) -> AirConditionerSnapshot:
        """Read a fresh identity/capability/state snapshot from this unit."""

        try:
            return await self.client.async_read_snapshot()
        except (OSError, TimeoutError, ProtocolError) as exc:
            raise UpdateFailed(str(exc)) from exc
        except Exception as exc:
            # bleak-retry-connector exceptions do not share a portable base type.
            # They are still update failures rather than optimistic state.
            raise UpdateFailed(f"PAPAGZ GATT transaction failed: {exc}") from exc
