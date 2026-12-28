"""Home Assistant Bluetooth discovery flow for PAPAGZ air conditioners."""

from __future__ import annotations

from typing import Any, Callable

from homeassistant import config_entries

from .client import MissingIdentityError, PapagzClient, PapagzClientError
from .const import CONF_ADDRESS, CONF_CATEGORY, CONF_DEV_ID, CONF_MAC, CONF_MODEL, DOMAIN
from .probe import is_papagz_name
from .protocol import ProtocolError


class PAPAGZConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Discover a unit, resolve its DevID, and create a stable entry."""

    VERSION = 1
    _client_factory: Callable[..., PapagzClient] = PapagzClient

    async def async_step_bluetooth(self, discovery_info: Any) -> Any:
        """Handle one Home Assistant Bluetooth discovery callback."""

        if not getattr(discovery_info, "connectable", False):
            return self.async_abort(reason="not_connectable")
        if not is_papagz_name(getattr(discovery_info, "name", None)):
            return self.async_abort(reason="not_papagz")

        client = self._client_factory(
            address=discovery_info.address,
            hass=self.hass,
            device=discovery_info.device,
        )
        try:
            snapshot = await client.async_read_snapshot()
        except MissingIdentityError:
            return self.async_abort(reason="missing_identity")
        except (PapagzClientError, ProtocolError, OSError, TimeoutError):
            return self.async_abort(reason="cannot_connect")
        except Exception:
            # bleak-retry-connector can expose backend-specific exception types.
            return self.async_abort(reason="cannot_connect")

        identity = snapshot.identity
        await self.async_set_unique_id(identity.dev_id)
        data = {
            CONF_ADDRESS: discovery_info.address,
            CONF_DEV_ID: identity.dev_id,
            CONF_MAC: identity.mac,
            CONF_CATEGORY: identity.category,
            CONF_MODEL: identity.model,
        }
        self._abort_if_unique_id_configured(updates=data, reload_on_update=True)
        return self.async_create_entry(title=f"Panasonic {identity.model}", data=data)
