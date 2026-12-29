"""Shared collection of PAPAGZ identity and confirmed-state indications."""

from __future__ import annotations

import asyncio
import logging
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

_LOGGER = logging.getLogger(__name__)
_MAX_CAPTURED_DIAGNOSTIC_FRAMES = 8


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
        self.a1_frame_count = 0
        self.incomplete_a1_count = 0
        self.incomplete_a1_frames: list[bytes] = []
        self.unexpected_frames: list[bytes] = []
        self.last_unmatched_reasons: tuple[str, ...] = ()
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
        self.a1_frame_count = 0
        self.incomplete_a1_count = 0
        self.incomplete_a1_frames = []
        self.unexpected_frames = []
        self.last_unmatched_reasons = ()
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
                self.a1_frame_count += 1
                if self.expected_state is None:
                    self.state = candidate
                else:
                    mismatches = self.expected_state.describe_mismatches(
                        candidate, allow_omitted_epcs=self.allow_omitted_epcs
                    )
                    if not mismatches:
                        self.state = candidate
                    else:
                        self.saw_unmatched_state = True
                        self.last_unmatched_reasons = tuple(mismatches)
            else:
                if len(self.unexpected_frames) < _MAX_CAPTURED_DIAGNOSTIC_FRAMES:
                    self.unexpected_frames.append(raw)
                _LOGGER.debug(
                    "PAPAGZ ignored 0x%02X indication (%d bytes): %s",
                    raw[0],
                    len(raw),
                    raw.hex().upper(),
                )
        except IncompleteStateError as exc:
            if raw[0] == 0xA1:
                self.incomplete_a1_count += 1
                if len(self.incomplete_a1_frames) < _MAX_CAPTURED_DIAGNOSTIC_FRAMES:
                    self.incomplete_a1_frames.append(raw)
                _LOGGER.debug(
                    "PAPAGZ received incomplete A1 frame (%d bytes, %s): %s",
                    len(raw),
                    exc,
                    raw.hex().upper(),
                )
            return
        except ProtocolError as exc:
            self.protocol_error = exc
            self.complete.set()
            return

        if self.state is not None and (
            not self.require_identity or self.identity is not None
        ):
            self.complete.set()

    def describe_timeout(self, timeout: float, *, phase: str = "post-write") -> str:
        """Summarize why confirmation timed out for logs and service errors."""

        if self.last_unmatched_reasons:
            reasons = ", ".join(self.last_unmatched_reasons)
            return (
                f"received {self.a1_frame_count} A1 frame(s) within {timeout:g}s, "
                f"none matched: {reasons}"
            )
        if self.incomplete_a1_count > 0:
            samples = ", ".join(
                dict.fromkeys(
                    frame.hex().upper() for frame in self.incomplete_a1_frames
                )
            )
            sample_suffix = f" ({samples})" if samples else ""
            return (
                f"received {self.incomplete_a1_count} incomplete A1 fragment(s) "
                f"within {timeout:g}s without a complete state{sample_suffix}"
            )
        if self.unexpected_frames:
            samples = ", ".join(
                dict.fromkeys(frame.hex().upper() for frame in self.unexpected_frames)
            )
            return (
                f"no {phase} A1 indication arrived within {timeout:g}s "
                f"(received non-state indication(s): {samples})"
            )
        return f"no {phase} A1 indication arrived within {timeout:g}s"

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
