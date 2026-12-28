"""Pure helpers for PAPAGZ config-entry route data."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .const import CONF_ADDRESS, CONF_CATEGORY, CONF_DEV_ID, CONF_MAC, CONF_MODEL

if TYPE_CHECKING:
    from .client import AirConditionerSnapshot


def snapshot_entry_data(
    address: str, snapshot: AirConditionerSnapshot
) -> dict[str, str]:
    """Build mutable config-entry data from one verified snapshot."""

    identity = snapshot.identity
    return {
        CONF_ADDRESS: address,
        CONF_DEV_ID: identity.dev_id,
        CONF_MAC: identity.mac,
        CONF_CATEGORY: identity.category,
        CONF_MODEL: identity.model,
    }
