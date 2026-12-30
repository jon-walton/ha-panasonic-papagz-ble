import asyncio
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

from custom_components.panasonic_papagz_ble.client import (
    GattTransportError,
    IdentityMismatchError,
    MissingIdentityError,
    MissingStateError,
    PapagzClient,
    UnconfirmedWriteError,
    UnsupportedTemperatureStepError,
)
from custom_components.panasonic_papagz_ble.protocol import (
    CommandIntent,
    HvacMode,
    Identity,
    MalformedFrameError,
    decode_capabilities,
    decode_confirmed_state,
    plan_command,
)


B1 = bytes.fromhex(
    "b12c017b22446576494422203a20224238313244414641343443435f"
    "303930305f43532d5931384b5431304e22207d"
)
A1 = bytes.fromhex(
    "a17715"
    "8000013084000a2a00000b01000000000088000142a0000141b0000143"
    "b30001130d0101431201030000006b0101006c0101016d0101006e010100"
    "6f0101007f011443532d3234000053e42e0000000a000000000000c0010100"
    "c1010100c4010100c80103000168c90103000168f201022000f4010141"
)


class FakeGattTransport:
    """A GATT seam: the fake acts exactly like the connected client boundary."""

    def __init__(self, *, frames: tuple[bytes, ...]) -> None:
        self.frames = frames
        self.callback = None
        self.started_uuid: str | None = None
        self.read_uuid: str | None = None
        self.stopped_uuid: str | None = None
        self.disconnected = False

    async def start_notify(self, uuid: str, callback) -> None:
        self.started_uuid = uuid
        self.callback = callback

    async def read_gatt_char(self, uuid: str) -> bytes:
        self.read_uuid = uuid
        assert self.callback is not None
        for frame in self.frames:
            self.callback(None, bytearray(frame))
        return b"0,83,228,46,0,0"

    async def stop_notify(self, uuid: str) -> None:
        self.stopped_uuid = uuid

    async def disconnect(self) -> None:
        self.disconnected = True


class CommandGattTransport(FakeGattTransport):
    """Fake GATT session with an initial state and post-write confirmation."""

    def __init__(
        self,
        *,
        initial_state: bytes,
        confirmation: bytes | tuple[bytes, ...],
        confirmation_delay: float = 0.0,
    ) -> None:
        super().__init__(frames=(B1, initial_state))
        raw_confirmations = (
            (confirmation,) if isinstance(confirmation, bytes) else confirmation
        )
        self.full_confirmations = raw_confirmations
        self.confirmations = tuple(
            to_16_prop_a1(frame) for frame in raw_confirmations
        )
        self.confirmation_delay = confirmation_delay
        self.writes: list[bytes] = []
        self.write_times: list[float] = []

    async def read_gatt_char(self, uuid: str) -> bytes:
        return await super().read_gatt_char(uuid)

    async def write_gatt_char(self, uuid: str, data: bytes, *, response=None) -> None:
        self.writes.append(bytes(data))
        self.write_times.append(asyncio.get_running_loop().time())
        if self.full_confirmations and self.full_confirmations[-1][:1] == b"\xa1":
            self.frames = (B1, self.full_confirmations[-1])
        assert self.callback is not None
        if self.confirmation_delay > 0:
            loop = asyncio.get_running_loop()
            for confirmation in self.confirmations:
                loop.call_later(
                    self.confirmation_delay,
                    self.callback,
                    None,
                    bytearray(confirmation),
                )
            return
        for confirmation in self.confirmations:
            self.callback(None, bytearray(confirmation))


POST_WRITE_OMITTED_EPCS = (0x1201, 0x6B01, 0x6C01, 0x7F01, 0xC101)


def without_epc(frame: bytes, epc: int) -> bytes:
    payload = frame[3:]
    offset = 0
    while offset < len(payload):
        value_length = payload[offset + 2]
        end = offset + 3 + value_length
        if int.from_bytes(payload[offset : offset + 2], "big") == epc:
            payload = payload[:offset] + payload[end:]
            return bytes((0xA1, len(payload), frame[2] - 1)) + payload
        offset = end
    raise AssertionError(f"EPC 0x{epc:04X} not found")


def to_16_prop_a1(frame: bytes) -> bytes:
    """Strip the five EPCs omitted by hardware in post-write 0xA1 frames."""

    if len(frame) < 3 or frame[0] != 0xA1 or frame[1] + 3 != len(frame):
        return frame
    result = frame
    for epc in POST_WRITE_OMITTED_EPCS:
        payload = result[3:]
        offset = 0
        while offset < len(payload):
            value_length = payload[offset + 2]
            end = offset + 3 + value_length
            if offset + 3 > len(payload) or end > len(payload):
                return frame
            if int.from_bytes(payload[offset : offset + 2], "big") == epc:
                result = without_epc(result, epc)
                break
            offset = end
    return result


class PapagzClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_reads_through_real_protocol_path_using_fake_gatt(self) -> None:
        transport = FakeGattTransport(frames=(B1, A1))

        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(transport),
            indication_timeout=0.05,
        )
        snapshot = await client.async_read_snapshot()

        self.assertEqual(snapshot.identity.dev_id, "B812DAFA44CC_0900_CS-Y18KT10N")
        self.assertEqual(snapshot.identity.model, "CS-Y18KT10N")
        self.assertEqual(snapshot.capabilities.temperature_step, 1.0)
        self.assertTrue(snapshot.state.power)
        self.assertEqual(snapshot.state.target_temperature, 19.0)
        self.assertEqual(transport.started_uuid, "0000b007-0000-1000-8000-00805f9b34fb")
        self.assertEqual(transport.read_uuid, "0000b008-0000-1000-8000-00805f9b34fb")
        self.assertEqual(transport.stopped_uuid, "0000b007-0000-1000-8000-00805f9b34fb")
        self.assertTrue(transport.disconnected)

    async def test_poll_ignores_sparse_a1_until_a_complete_state_arrives(self) -> None:
        transport = FakeGattTransport(
            frames=(B1, without_epc(A1, 0x8000), A1)
        )
        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(transport),
            indication_timeout=0.01,
        )

        snapshot = await client.async_read_snapshot()

        self.assertTrue(snapshot.state.power)
        self.assertEqual(snapshot.identity.dev_id, "B812DAFA44CC_0900_CS-Y18KT10N")

    async def test_heat_to_fan_ignores_sparse_a1_until_complete_state(self) -> None:
        fan_only = A1.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000145")
        )
        transport = CommandGattTransport(
            initial_state=A1,
            confirmation=(without_epc(fan_only, 0x8000), fan_only),
        )
        transport.frames = (B1, without_epc(A1, 0x8000), A1)
        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(transport),
            indication_timeout=0.01,
        )

        state = await client.async_write_command(
            bytes.fromhex("a00c0380000130b0000145c4010100"),
            expected=CommandIntent(power=True, mode=HvacMode.FAN_ONLY),
        )

        self.assertTrue(state.power)
        self.assertEqual(state.mode, HvacMode.FAN_ONLY)
        self.assertEqual(
            transport.writes,
            [bytes.fromhex("a00c0380000130b0000145c4010100")],
        )

    async def test_poll_rejects_malformed_and_invalid_complete_a1(self) -> None:
        invalid_required = without_epc(A1, 0x8000).replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b000017f")
        )
        invalid_cases = (
            ("malformed", b"\xA1\x05\x01\x80"),
            ("invalid-required", invalid_required),
        )
        for name, invalid in invalid_cases:
            with self.subTest(path=name):
                transport = FakeGattTransport(frames=(B1, invalid, A1))
                client = PapagzClient(
                    address="route-address",
                    ble_device=object(),
                    connector=lambda *_args, **_kwargs: _resolved(transport),
                    indication_timeout=0.01,
                )

                with self.assertRaises(MalformedFrameError):
                    await client.async_read_snapshot()

    async def test_command_rejects_a_different_dev_id_before_write(self) -> None:
        mismatched_b1 = B1.replace(b"B812DAFA44CC", b"AAAAAAAAAAAA")
        transport = CommandGattTransport(initial_state=A1, confirmation=A1)
        transport.frames = (mismatched_b1, A1)
        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(transport),
            expected_identity=Identity(
                dev_id="B812DAFA44CC_0900_CS-Y18KT10N",
                mac="B8:12:DA:FA:44:CC",
                category="0900",
                model="CS-Y18KT10N",
            ),
            indication_timeout=0.01,
            command_setup_attempts=1,
        )

        with self.assertRaisesRegex(IdentityMismatchError, "different PAPAGZ DevID"):
            await client.async_write_command(
                bytes.fromhex("a0080280000130d0000141"),
                expected=CommandIntent(power=True),
            )

        self.assertEqual(transport.writes, [])
        self.assertTrue(transport.disconnected)

    async def test_command_rejects_fractional_temperature_step_before_write(self) -> None:
        class FractionalCapabilityGatt(CommandGattTransport):
            async def read_gatt_char(self, uuid: str) -> bytes:
                await super().read_gatt_char(uuid)
                return b"4,83,228,46,0,0"

        transport = FractionalCapabilityGatt(initial_state=A1, confirmation=A1)
        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(transport),
            indication_timeout=0.01,
            command_setup_attempts=1,
        )

        with self.assertRaisesRegex(
            UnsupportedTemperatureStepError, "fractional temperature step"
        ):
            await client.async_write_command(
                bytes.fromhex("a0080280000130d0000141"),
                expected=CommandIntent(power=True),
            )

        self.assertEqual(transport.writes, [])
        self.assertTrue(transport.disconnected)

    async def test_command_setup_rejects_malformed_and_invalid_a1_before_write(self) -> None:
        invalid_required = without_epc(A1, 0x8000).replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b000017f")
        )
        invalid_cases = (
            ("malformed", b"\xA1\x05\x01\x80"),
            ("invalid-required", invalid_required),
        )
        for name, invalid in invalid_cases:
            with self.subTest(path=name):
                transport = CommandGattTransport(
                    initial_state=A1, confirmation=A1
                )
                transport.frames = (B1, invalid, A1)
                client = PapagzClient(
                    address="route-address",
                    ble_device=object(),
                    connector=lambda *_args, **_kwargs: _resolved(transport),
                    indication_timeout=0.01,
                    command_setup_attempts=1,
                )

                with self.assertRaises(MalformedFrameError):
                    await client.async_write_command(
                        bytes.fromhex("a0080280000130d0000141"),
                        expected=CommandIntent(power=True),
                    )
                self.assertEqual(transport.writes, [])

    async def test_idempotent_command_accepts_pre_write_matching_full_state(self) -> None:
        transport = CommandGattTransport(initial_state=A1, confirmation=())
        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(transport),
            indication_timeout=0.05,
        )
        expected = CommandIntent(
            power=True,
            mode=HvacMode.HEAT,
            nanoe=True,
            alone_nanoe=False,
        )

        command = asyncio.create_task(
            client.async_write_command(
                bytes.fromhex("a0110480000130b0000143f201022000c4010100"),
                expected=expected,
            )
        )
        while not transport.writes:
            await asyncio.sleep(0)
        await asyncio.sleep(0.02)
        self.assertFalse(
            command.done(),
            "matching pre-write A1 must not bypass the confirmation window",
        )

        state = await command

        elapsed_after_write = (
            asyncio.get_running_loop().time() - transport.write_times[0]
        )
        self.assertGreaterEqual(
            elapsed_after_write,
            0.045,
            "idempotent fallback must wait for the full indication timeout",
        )
        self.assertTrue(state.power)
        self.assertEqual(state.mode, HvacMode.HEAT)
        self.assertTrue(state.nanoe)
        self.assertFalse(state.alone_nanoe)
        self.assertEqual(len(transport.writes), 1)

    async def test_idempotent_command_rejects_post_write_mismatch_without_fallback(self) -> None:
        mismatching = A1.replace(
            bytes.fromhex("f201022000"), bytes.fromhex("f201020000")
        )
        transport = CommandGattTransport(
            initial_state=A1, confirmation=mismatching
        )
        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(transport),
            indication_timeout=0.01,
        )

        with self.assertRaises(UnconfirmedWriteError) as raised:
            await client.async_write_command(
                bytes.fromhex("a0110480000130b0000143f201022000c4010100"),
                expected=CommandIntent(
                    power=True,
                    mode=HvacMode.HEAT,
                    nanoe=True,
                    alone_nanoe=False,
                ),
            )

        self.assertTrue(raised.exception.write_attempted)
        self.assertEqual(len(transport.writes), 1)

    async def test_command_confirmation_rejects_malformed_and_invalid_a1(self) -> None:
        invalid_required = without_epc(A1, 0x8000).replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b000017f")
        )
        invalid_cases = (
            ("malformed", b"\xA1\x05\x01\x80"),
            ("invalid-required", invalid_required),
        )
        for name, invalid in invalid_cases:
            with self.subTest(path=name):
                transport = CommandGattTransport(
                    initial_state=A1, confirmation=(invalid, A1)
                )
                client = PapagzClient(
                    address="route-address",
                    ble_device=object(),
                    connector=lambda *_args, **_kwargs: _resolved(transport),
                    indication_timeout=0.01,
                )

                with self.assertRaises(UnconfirmedWriteError) as raised:
                    await client.async_write_command(
                        bytes.fromhex("a0080280000130d0000141"),
                        expected=CommandIntent(power=True),
                    )
                self.assertTrue(raised.exception.write_attempted)
                self.assertEqual(len(transport.writes), 1)

    async def test_command_retries_setup_before_write_without_replaying_attempt(self) -> None:
        command_transport = CommandGattTransport(initial_state=A1, confirmation=A1)
        connector_calls = 0

        async def connector(*_args, **_kwargs):
            nonlocal connector_calls
            connector_calls += 1
            if connector_calls == 1:
                raise OSError("radio busy")
            return command_transport

        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=connector,
            indication_timeout=0.01,
        )

        state = await client.async_write_command(
            bytes.fromhex("a0080280000130d0000141"),
            expected=CommandIntent(
                power=True, mode=HvacMode.HEAT, target_temperature=19
            ),
        )

        self.assertTrue(state.power)
        self.assertEqual(connector_calls, 2)
        self.assertEqual(len(command_transport.writes), 1)

    async def test_command_initial_state_is_bounded_before_any_write(self) -> None:
        transports = [
            CommandGattTransport(initial_state=A1, confirmation=A1),
            CommandGattTransport(initial_state=A1, confirmation=A1),
        ]
        for transport in transports:
            transport.frames = (B1,)
        connector_calls = 0

        async def connector(*_args, **_kwargs):
            nonlocal connector_calls
            transport = transports[connector_calls]
            connector_calls += 1
            return transport

        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=connector,
            indication_timeout=0.01,
        )

        with self.assertRaisesRegex(MissingStateError, "initial A1"):
            await client.async_write_command(
                bytes.fromhex("a0080280000130d0000141"),
                expected=CommandIntent(power=True),
            )

        self.assertEqual(connector_calls, 2)
        self.assertTrue(all(not transport.writes for transport in transports))

    async def test_command_write_timeout_releases_the_transaction(self) -> None:
        class HangingWriteGatt(CommandGattTransport):
            def __init__(self) -> None:
                super().__init__(initial_state=A1, confirmation=A1)
                self.write_started = asyncio.Event()

            async def write_gatt_char(self, uuid, data, *, response=None) -> None:
                self.writes.append(bytes(data))
                self.write_started.set()
                await asyncio.Event().wait()

        transport = HangingWriteGatt()
        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(transport),
            gatt_operation_timeout=0.01,
            indication_timeout=0.01,
        )

        with self.assertRaisesRegex(GattTransportError, "write.*timed out") as raised:
            await client.async_write_command(
                bytes.fromhex("a0080280000130d0000141"),
                expected=CommandIntent(power=True),
            )

        self.assertTrue(raised.exception.write_attempted)
        self.assertTrue(transport.write_started.is_set())
        self.assertTrue(transport.disconnected)

    async def test_command_setup_timeout_includes_informative_error_message(self) -> None:
        class HangingCapabilityReadGatt(CommandGattTransport):
            async def read_gatt_char(self, _uuid: str) -> bytes:
                await asyncio.Event().wait()

        transport = HangingCapabilityReadGatt(initial_state=A1, confirmation=A1)
        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(transport),
            connect_timeout=0.01,
            indication_timeout=0.01,
            command_setup_attempts=1,
        )

        with self.assertRaisesRegex(
            GattTransportError, "setup for route-address exceeded"
        ) as raised:
            await client.async_write_command(
                bytes.fromhex("a0080280000130d0000141"),
                expected=CommandIntent(power=True),
            )

        self.assertFalse(raised.exception.write_attempted)
        self.assertEqual(transport.writes, [])
        self.assertTrue(transport.disconnected)

    async def test_notification_and_disconnect_teardown_are_bounded(self) -> None:
        class HangingCleanupGatt(FakeGattTransport):
            def __init__(self) -> None:
                super().__init__(frames=(B1, A1))
                self.stop_started = asyncio.Event()
                self.disconnect_started = asyncio.Event()

            async def stop_notify(self, uuid: str) -> None:
                self.stop_started.set()
                await asyncio.Event().wait()

            async def disconnect(self) -> None:
                self.disconnect_started.set()
                await asyncio.Event().wait()

        transport = HangingCleanupGatt()
        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(transport),
            teardown_timeout=0.01,
            indication_timeout=0.01,
        )

        snapshot = await asyncio.wait_for(client.async_read_snapshot(), timeout=0.1)

        self.assertEqual(snapshot.state.target_temperature, 19.0)
        self.assertTrue(transport.stop_started.is_set())
        self.assertTrue(transport.disconnect_started.is_set())

    async def test_write_failure_is_not_replayed_on_a_new_connection(self) -> None:
        class FailingWriteGatt(CommandGattTransport):
            async def write_gatt_char(self, uuid, data, *, response=None) -> None:
                self.writes.append(bytes(data))
                raise OSError("write response was lost")

        transport = FailingWriteGatt(initial_state=A1, confirmation=A1)
        connector_calls = 0
        configured_timeout = None

        async def connector(_device, timeout):
            nonlocal connector_calls, configured_timeout
            connector_calls += 1
            configured_timeout = timeout
            return transport

        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=connector,
            connect_timeout=15.0,
            indication_timeout=0.01,
        )

        with self.assertRaises(GattTransportError) as raised:
            await client.async_write_command(
                bytes.fromhex("a0080280000130d0000141"),
                expected=CommandIntent(power=True),
            )

        self.assertTrue(raised.exception.write_attempted)
        self.assertEqual(connector_calls, 1)
        self.assertEqual(configured_timeout, 15.0)
        self.assertEqual(len(transport.writes), 1)

    async def test_missing_identity_fails_instead_of_using_ble_address(self) -> None:
        transport = FakeGattTransport(frames=(A1,))
        client = PapagzClient(
            address="transient-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(transport),
            indication_timeout=0.01,
        )

        with self.assertRaisesRegex(MissingIdentityError, "B1 DevID"):
            await client.async_read_snapshot()

        self.assertTrue(transport.disconnected)

    async def test_non_targeted_command_confirms_immediately_on_16_prop_a1_and_delayed_indication(
        self,
    ) -> None:
        heat_21 = A1.replace(bytes.fromhex("b3000113"), bytes.fromhex("b3000115"))
        heat_21_16prop = to_16_prop_a1(heat_21)
        self.assertEqual(heat_21_16prop[2], 16)

        class DelayedIndicationGatt(CommandGattTransport):
            async def write_gatt_char(self, uuid: str, data: bytes, *, response=None) -> None:
                self.writes.append(bytes(data))
                assert self.callback is not None
                loop = asyncio.get_running_loop()
                for confirmation in self.confirmations:
                    loop.call_later(0.01, self.callback, None, bytearray(confirmation))

        transport = DelayedIndicationGatt(
            initial_state=A1, confirmation=heat_21_16prop
        )
        connector_calls = 0

        def connector(*_args, **_kwargs):
            nonlocal connector_calls
            connector_calls += 1
            return _resolved(transport)

        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=connector,
            indication_timeout=0.1,
        )

        state = await client.async_write_command(
            bytes.fromhex("a00c0380000130b0000143b3000115"),
            expected=CommandIntent(
                power=True, mode=HvacMode.HEAT, target_temperature=21, aux_heat=True
            ),
            readback_epcs=frozenset(),
        )

        self.assertEqual(connector_calls, 1)
        self.assertEqual(state.target_temperature, 21.0)
        self.assertTrue(state.aux_heat)
        self.assertNotIn(0x6C01, state.properties)

    async def test_explicit_6c01_write_verifies_via_single_read_only_b008_when_omitted(
        self,
    ) -> None:
        aux_off_full = A1.replace(bytes.fromhex("6c010101"), bytes.fromhex("6c010100"))
        aux_off_16prop = to_16_prop_a1(aux_off_full)
        write_transport = CommandGattTransport(
            initial_state=A1, confirmation=aux_off_16prop
        )

        class ReadOnlySnapshotGatt(FakeGattTransport):
            def __init__(self, frames: tuple[bytes, ...]) -> None:
                super().__init__(frames=frames)
                self.writes: list[bytes] = []

            async def write_gatt_char(self, uuid: str, data: bytes, *, response=None) -> None:
                self.writes.append(bytes(data))
                raise AssertionError("readback must never replay write")

        readback_transport = ReadOnlySnapshotGatt(frames=(B1, aux_off_full))
        transports = iter((write_transport, readback_transport))
        connector_calls = 0

        def connector(*_args, **_kwargs):
            nonlocal connector_calls
            connector_calls += 1
            return _resolved(next(transports))

        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=connector,
            indication_timeout=0.05,
        )

        state = await client.async_write_command(
            bytes.fromhex("a00802800001306c010100"),
            expected=CommandIntent(power=True, mode=HvacMode.HEAT, aux_heat=False),
            readback_epcs=frozenset({0x6C01}),
        )

        self.assertEqual(connector_calls, 2)
        self.assertEqual(len(write_transport.writes), 1)
        self.assertEqual(readback_transport.writes, [])
        self.assertTrue(write_transport.disconnected)
        self.assertTrue(readback_transport.disconnected)
        self.assertIs(state.aux_heat, False)
        self.assertEqual(state.properties[0x6C01], b"\x00")

        # Mismatching 0xB008 readback raises UnconfirmedWriteError without replaying
        write_transport_2 = CommandGattTransport(
            initial_state=A1, confirmation=aux_off_16prop
        )
        mismatch_readback = ReadOnlySnapshotGatt(frames=(B1, A1))
        transports_2 = iter((write_transport_2, mismatch_readback))
        client_2 = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(next(transports_2)),
            indication_timeout=0.05,
        )
        with self.assertRaises(UnconfirmedWriteError) as raised:
            await client_2.async_write_command(
                bytes.fromhex("a00802800001306c010100"),
                expected=CommandIntent(power=True, mode=HvacMode.HEAT, aux_heat=False),
                readback_epcs=frozenset({0x6C01}),
            )
        self.assertTrue(raised.exception.write_attempted)
        self.assertEqual(len(write_transport_2.writes), 1)
        self.assertEqual(mismatch_readback.writes, [])

    async def test_confirmation_timeout_reports_truthful_reason_and_reads_back_silent_readback_epc(
        self,
    ) -> None:
        # 1. Zero post-write A1 indications without readback_epcs reports no A1 arrived
        silent_transport = CommandGattTransport(initial_state=A1, confirmation=())
        silent_client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(silent_transport),
            indication_timeout=0.02,
        )
        with self.assertRaises(UnconfirmedWriteError) as silent_err:
            await silent_client.async_write_command(
                bytes.fromhex("a0060180000131"),
                expected=CommandIntent(power=False),
            )
        self.assertIn("no post-write A1 indication arrived", str(silent_err.exception))

        # 2. Unmatched post-write A1 reports which field(s) differed
        unmatched_transport = CommandGattTransport(initial_state=A1, confirmation=A1)
        unmatched_client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(unmatched_transport),
            indication_timeout=0.02,
        )
        with self.assertRaises(UnconfirmedWriteError) as unmatched_err:
            await unmatched_client.async_write_command(
                bytes.fromhex("a0060180000131"),
                expected=CommandIntent(power=False),
            )
        self.assertIn("none matched", str(unmatched_err.exception))
        self.assertIn("power (expected=False, got=True)", str(unmatched_err.exception))

        # 3. Silent write with readback_epcs falls back to one read-only 0xB008 readback
        illum_off_frame = A1.replace(
            bytes.fromhex("c1010100"), bytes.fromhex("c1010101")
        )
        silent_write = CommandGattTransport(initial_state=A1, confirmation=())
        readback = FakeGattTransport(frames=(B1, illum_off_frame))
        transports = iter((silent_write, readback))
        readback_client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(next(transports)),
            indication_timeout=0.02,
        )
        state = await readback_client.async_write_command(
            bytes.fromhex("a00601c1010101"),
            expected=CommandIntent(illumination=False),
            readback_epcs=frozenset({0xC101}),
        )
        self.assertIs(state.illumination, False)
        self.assertEqual(len(silent_write.writes), 1)
        self.assertTrue(readback.disconnected)

    async def test_post_write_readback_retries_transient_not_connected_without_replaying_write(
        self,
    ) -> None:
        aux_off_16prop = to_16_prop_a1(
            A1.replace(bytes.fromhex("6c010101"), bytes.fromhex("6c010100"))
        )
        aux_off_full = A1.replace(bytes.fromhex("6c010101"), bytes.fromhex("6c010100"))
        write_transport = CommandGattTransport(
            initial_state=A1, confirmation=aux_off_16prop
        )

        class NotConnectedReadbackGatt(FakeGattTransport):
            async def start_notify(self, char_uuid: str, callback) -> None:
                raise RuntimeError("[org.bluez.Error.NotConnected] Not Connected")

        flaky_readback = NotConnectedReadbackGatt(frames=(B1, aux_off_full))
        good_readback = FakeGattTransport(frames=(B1, aux_off_full))
        transports = iter((write_transport, flaky_readback, good_readback))
        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(next(transports)),
            indication_timeout=0.05,
        )

        state = await client.async_write_command(
            bytes.fromhex("a00802800001306c010100"),
            expected=CommandIntent(power=True, mode=HvacMode.HEAT, aux_heat=False),
            readback_epcs=frozenset({0x6C01}),
        )

        self.assertIs(state.aux_heat, False)
        self.assertEqual(len(write_transport.writes), 1)
        self.assertTrue(flaky_readback.disconnected)
        self.assertTrue(good_readback.disconnected)

    async def test_session_linger_reuses_open_connection_and_closes_after_idle(
        self,
    ) -> None:
        cool_frame = A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000142"))
        heat_frame = A1

        class MultiWriteTransport(FakeGattTransport):
            def __init__(self) -> None:
                super().__init__(frames=(B1, A1))
                self.writes: list[bytes] = []
                self.is_connected = True

            async def write_gatt_char(
                self, _uuid: str, data: bytes, *, response: bool | None = None
            ) -> None:
                self.writes.append(bytes(data))
                next_frame = cool_frame if len(self.writes) == 1 else heat_frame
                self.callback(None, bytearray(to_16_prop_a1(next_frame)))

        first_transport = MultiWriteTransport()
        second_transport = MultiWriteTransport()
        transports = iter((first_transport, second_transport))
        connect_times: list[float] = []

        def connector(*_args, **_kwargs):
            connect_times.append(asyncio.get_running_loop().time())
            return _resolved(next(transports))

        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=connector,
            indication_timeout=0.05,
            session_linger_seconds=0.08,
            disconnect_cooldown=0.05,
        )

        # First and second commands reuse one connection without disconnecting
        state1 = await client.async_write_command(
            bytes.fromhex("a00601b0000142"),
            expected=CommandIntent(power=True, mode=HvacMode.COOL),
        )
        state2 = await client.async_write_command(
            bytes.fromhex("a00601b0000143"),
            expected=CommandIntent(power=True, mode=HvacMode.HEAT),
        )
        self.assertEqual(state1.mode, HvacMode.COOL)
        self.assertEqual(state2.mode, HvacMode.HEAT)
        self.assertEqual(len(connect_times), 1)
        self.assertEqual(len(first_transport.writes), 2)
        self.assertFalse(first_transport.disconnected)

        # After idle linger expires, transport closes cleanly
        await asyncio.sleep(0.12)
        self.assertTrue(first_transport.disconnected)

        # Next command reconnects cleanly after cooldown
        await client.async_write_command(
            bytes.fromhex("a00601b0000142"),
            expected=CommandIntent(power=True, mode=HvacMode.COOL),
        )
        self.assertEqual(len(connect_times), 2)
        await client.async_close()
        self.assertTrue(second_transport.disconnected)

    async def test_session_linger_reconnects_when_transport_dropped(self) -> None:
        cool_frame = A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000142"))

        class DroppableTransport(FakeGattTransport):
            def __init__(self) -> None:
                super().__init__(frames=(B1, A1))
                self.writes: list[bytes] = []
                self.is_connected = True

            async def write_gatt_char(
                self, _uuid: str, data: bytes, *, response: bool | None = None
            ) -> None:
                self.writes.append(bytes(data))
                self.callback(None, bytearray(to_16_prop_a1(cool_frame)))

        dropped = DroppableTransport()
        fresh = DroppableTransport()
        transports = iter((dropped, fresh))
        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(next(transports)),
            indication_timeout=0.05,
            session_linger_seconds=0.5,
        )

        await client.async_write_command(
            bytes.fromhex("a00601b0000142"),
            expected=CommandIntent(power=True, mode=HvacMode.COOL),
        )
        dropped.is_connected = False

        await client.async_write_command(
            bytes.fromhex("a00601b0000142"),
            expected=CommandIntent(power=True, mode=HvacMode.COOL),
        )
        self.assertTrue(dropped.disconnected)
        self.assertEqual(len(dropped.writes), 1)
        self.assertEqual(len(fresh.writes), 1)
        await client.async_close()
        self.assertTrue(fresh.disconnected)

    async def test_setup_retries_up_to_configured_attempts_and_annotates_phase(
        self,
    ) -> None:
        class FlakyStartNotifyTransport(FakeGattTransport):
            async def start_notify(self, _uuid: str, _callback) -> None:
                raise RuntimeError("[org.bluez.Error.NotConnected] Not Connected")

        good = CommandGattTransport(initial_state=A1, confirmation=A1)
        attempts = 0

        async def connector(*_args, **_kwargs):
            nonlocal attempts
            attempts += 1
            if attempts < 4:
                return FlakyStartNotifyTransport(frames=(B1, A1))
            return good

        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=connector,
            indication_timeout=0.02,
            command_setup_attempts=4,
        )

        state = await client.async_write_command(
            bytes.fromhex("a0080280000130d0000141"),
            expected=CommandIntent(power=True),
        )
        self.assertTrue(state.power)
        self.assertEqual(attempts, 4)

        # When exhausted, phase (start_notify) is reported truthfully
        failing_client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(
                FlakyStartNotifyTransport(frames=(B1, A1))
            ),
            indication_timeout=0.02,
            command_setup_attempts=1,
        )
        with self.assertRaisesRegex(GattTransportError, "start_notify failed"):
            await failing_client.async_write_command(
                bytes.fromhex("a0080280000130d0000141"),
                expected=CommandIntent(power=True),
            )

    async def test_initial_state_timeout_reports_incomplete_a1_hex_frames_and_debug_logs(
        self,
    ) -> None:
        empty_a1 = bytes.fromhex("a10000")
        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(
                FakeGattTransport(frames=(B1, empty_a1))
            ),
            indication_timeout=0.01,
        )

        with self.assertLogs(
            "custom_components.panasonic_papagz_ble.indication", level="DEBUG"
        ) as logs:
            with self.assertRaises(MissingStateError) as raised:
                await client.async_read_snapshot()

        message = str(raised.exception)
        self.assertIn("initial A1", message)
        self.assertIn("1 incomplete A1 fragment(s)", message)
        self.assertIn("A10000", message)
        self.assertTrue(any("A10000" in entry for entry in logs.output))

    async def test_idempotent_heat_command_succeeds_when_16_prop_pre_write_state_omits_6c01(
        self,
    ) -> None:
        omitted_heat = to_16_prop_a1(A1)
        transport = CommandGattTransport(initial_state=omitted_heat, confirmation=())
        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(transport),
            indication_timeout=0.01,
        )
        planned = plan_command(
            CommandIntent(mode=HvacMode.HEAT),
            confirmed_state=decode_confirmed_state(A1),
            capabilities=decode_capabilities(b"0,83,228,46,0,0"),
            beep=False,
        )

        state = await client.async_write_command(
            planned.frame,
            expected=planned.expected,
            readback_epcs=planned.readback_epcs,
        )

        self.assertEqual(len(transport.writes), 1)
        self.assertIs(state.power, True)
        self.assertEqual(state.mode, HvacMode.HEAT)
        self.assertIsNone(state.aux_heat)

    async def test_poll_retries_with_fresh_services_cache_when_characteristic_missing(
        self,
    ) -> None:
        class MissingCharacteristicGatt(FakeGattTransport):
            async def start_notify(self, uuid, callback) -> None:
                raise RuntimeError(
                    f"Characteristic {uuid} was not found!"
                )

        use_cache_flags: list[bool] = []
        transports = iter(
            (
                MissingCharacteristicGatt(frames=(B1, A1)),
                FakeGattTransport(frames=(B1, A1)),
                TimeoutError(),
                FakeGattTransport(frames=(B1, A1)),
            )
        )

        async def fake_establish_connection(
            _client_class,
            _device,
            _name,
            *,
            use_services_cache=True,
            **_kwargs,
        ):
            use_cache_flags.append(use_services_cache)
            outcome = next(transports)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        cleared_addresses: list[str] = []

        async def fake_clear_cache(address: str) -> bool:
            cleared_addresses.append(address)
            return True

        fake_bleak = ModuleType("bleak")
        fake_bleak.BleakClient = object
        fake_brc = ModuleType("bleak_retry_connector")
        fake_brc.establish_connection = fake_establish_connection
        fake_brc.clear_cache = fake_clear_cache

        client = PapagzClient(
            address="route-address",
            ble_device=object(),
            indication_timeout=0.01,
        )

        with patch.dict(
            sys.modules,
            {"bleak": fake_bleak, "bleak_retry_connector": fake_brc},
        ):
            # Poll 1 hits stale service cache -> immediately retries with use_services_cache=False
            snapshot = await client.async_read_snapshot()
            self.assertEqual(snapshot.state.target_temperature, 19.0)
            self.assertEqual(use_cache_flags, [True, False])
            self.assertEqual(cleared_addresses, ["route-address"])

            # Poll 2 connects with timeout -> subsequent Poll 3 also clears cache (use_services_cache=False)
            with self.assertRaises(GattTransportError):
                await client.async_read_snapshot()
            snapshot_after_timeout = await client.async_read_snapshot()
            self.assertEqual(snapshot_after_timeout.state.target_temperature, 19.0)
            self.assertEqual(use_cache_flags, [True, False, True, False])
            self.assertEqual(cleared_addresses, ["route-address", "route-address"])


async def _resolved(value):
    return value


if __name__ == "__main__":
    unittest.main()
