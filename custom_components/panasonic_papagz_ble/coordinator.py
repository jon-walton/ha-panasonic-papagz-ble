"""Per-entry coordinator for PAPAGZ confirmed state."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import AirConditionerSnapshot, PapagzClient
from .const import DOMAIN
from .protocol import ProtocolError

_LOGGER = logging.getLogger(__name__)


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
