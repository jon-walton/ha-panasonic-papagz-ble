"""Home Assistant Bluetooth discovery flow for PAPAGZ air conditioners."""

from __future__ import annotations

from typing import Any, Callable

import voluptuous as vol
from homeassistant import config_entries

from .client import (
    MissingIdentityError,
    PapagzClient,
    PapagzClientError,
    UnsupportedTemperatureStepError,
)
from .config_entry import snapshot_entry_data
from .const import (
    CONF_BEEP_ON_COMMAND,
    CONF_PROTOCOL_DIAGNOSTICS,
    CONFIG_ENTRY_VERSION,
    DEFAULT_BEEP_ON_COMMAND,
    DEFAULT_PROTOCOL_DIAGNOSTICS,
    DOMAIN,
)
from .probe import is_papagz_name
from .protocol import ProtocolError


class PAPAGZOptionsFlow(config_entries.OptionsFlow):
    """Edit one air conditioner's command and diagnostics options."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> Any:
        """Persist entry options without opening a BLE connection."""

        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    CONF_BEEP_ON_COMMAND: user_input[CONF_BEEP_ON_COMMAND],
                    CONF_PROTOCOL_DIAGNOSTICS: user_input.get(
                        CONF_PROTOCOL_DIAGNOSTICS,
                        self.config_entry.options.get(
                            CONF_PROTOCOL_DIAGNOSTICS,
                            DEFAULT_PROTOCOL_DIAGNOSTICS,
                        ),
                    ),
                },
            )

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_BEEP_ON_COMMAND,
                        default=self.config_entry.options.get(
                            CONF_BEEP_ON_COMMAND,
                            DEFAULT_BEEP_ON_COMMAND,
                        ),
                    ): bool,
                    vol.Required(
                        CONF_PROTOCOL_DIAGNOSTICS,
                        default=self.config_entry.options.get(
                            CONF_PROTOCOL_DIAGNOSTICS,
                            DEFAULT_PROTOCOL_DIAGNOSTICS,
                        ),
                    ): bool,
                }
            ),
        )


class PAPAGZConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Discover a unit, resolve its DevID, and create a stable entry."""

    VERSION = CONFIG_ENTRY_VERSION
    _client_factory: Callable[..., PapagzClient] = PapagzClient

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> PAPAGZOptionsFlow:
        """Return the per-entry Options flow."""

        return PAPAGZOptionsFlow(config_entry)

    async def async_step_bluetooth(self, discovery_info: Any) -> Any:
        """Handle one Home Assistant Bluetooth discovery callback."""

        if not getattr(discovery_info, "connectable", False):
            return self.async_abort(reason="not_connectable")
        if not is_papagz_name(getattr(discovery_info, "name", None)):
            return self.async_abort(reason="not_papagz")

        client = self._client_factory(
            address=discovery_info.address,
            hass=self.hass,
            ble_device=discovery_info.device,
        )
        try:
            snapshot = await client.async_read_snapshot()
        except MissingIdentityError:
            return self.async_abort(reason="missing_identity")
        except UnsupportedTemperatureStepError:
            return self.async_abort(reason="unsupported_temperature_step")
        except (PapagzClientError, ProtocolError, OSError, TimeoutError):
            return self.async_abort(reason="cannot_connect")
        except Exception:
            # bleak-retry-connector can expose backend-specific exception types.
            return self.async_abort(reason="cannot_connect")

        if snapshot.capabilities.temperature_step != 1.0:
            return self.async_abort(reason="unsupported_temperature_step")

        identity = snapshot.identity
        await self.async_set_unique_id(identity.dev_id)
        data = snapshot_entry_data(discovery_info.address, snapshot)
        self._abort_if_unique_id_configured(updates=data, reload_on_update=True)
        return self.async_create_entry(
            title=identity.display_name,
            data=data,
            options={
                CONF_BEEP_ON_COMMAND: DEFAULT_BEEP_ON_COMMAND,
                CONF_PROTOCOL_DIAGNOSTICS: DEFAULT_PROTOCOL_DIAGNOSTICS,
            },
        )
