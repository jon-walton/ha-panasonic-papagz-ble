"""Shared collection of PAPAGZ identity and confirmed-state indications."""

from __future__ import annotations

import asyncio
from typing import Any

from .const import INDICATE_CHARACTERISTIC_UUID
from .protocol import (
    CommandIntent,
    ConfirmedState,
    Identity,
    IncompleteStateError,
    ProtocolError,
    decode_confirmed_state,
    decode_identity,
)


class PapagzIndicationCollection:
    """Decode one indication phase and complete once its expected state arrives."""

    def __init__(
        self,
        *,
        require_identity: bool = False,
        expected_state: CommandIntent | None = None,
        allow_omitted_epcs: frozenset[int] = frozenset(),
    ) -> None:
        self.require_identity = require_identity
        self.expected_state = expected_state
        self.allow_omitted_epcs = allow_omitted_epcs
        self._previous_state: ConfirmedState | None = None
        self.identity: Identity | None = None
        self.state: ConfirmedState | None = None
        self.saw_unmatched_state = False
        self.protocol_error: ProtocolError | None = None
        self.complete = asyncio.Event()

    def expect(
        self,
        expected_state: CommandIntent,
        *,
        require_identity: bool = False,
        allow_omitted_epcs: frozenset[int] = frozenset(),
    ) -> None:
        """Reset collection for a later phase on the same subscription."""

        self.require_identity = require_identity
        self._previous_state = self.state
        self.expected_state = expected_state
        self.allow_omitted_epcs = allow_omitted_epcs
        self.identity = None
        self.state = None
        self.saw_unmatched_state = False
        self.protocol_error = None
        self.complete = asyncio.Event()

    def handle(self, _sender: Any, data: bytearray) -> None:
        """Collect a B1 or matching A1 without performing any transport I/O."""

        raw = bytes(data)
        if not raw:
            return
        try:
            if raw[0] == 0xB1:
                self.identity = decode_identity(raw)
            elif raw[0] == 0xA1:
                candidate = decode_confirmed_state(raw).with_retained_optional_state(
                    self._previous_state
                )
                if self.expected_state is None or self.expected_state.matches(
                    candidate, allow_omitted_epcs=self.allow_omitted_epcs
                ):
                    self.state = candidate
                else:
                    self.saw_unmatched_state = True
        except IncompleteStateError:
            return
        except ProtocolError as exc:
            self.protocol_error = exc
            self.complete.set()
            return

        if self.state is not None and (
            not self.require_identity or self.identity is not None
        ):
            self.complete.set()

    async def wait(self, timeout: float) -> None:
        """Wait for the collection boundary, propagating the standard timeout."""

        await asyncio.wait_for(self.complete.wait(), timeout=timeout)


async def start_indication_subscription(
    transport: Any, collection: PapagzIndicationCollection, *, timeout: float
) -> None:
    """Subscribe one transport to the shared PAPAGZ indication callback."""

    await asyncio.wait_for(
        transport.start_notify(INDICATE_CHARACTERISTIC_UUID, collection.handle),
        timeout=timeout,
    )
