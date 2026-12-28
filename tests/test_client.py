import asyncio
import unittest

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
        self, *, initial_state: bytes, confirmation: bytes | tuple[bytes, ...]
    ) -> None:
        super().__init__(frames=(B1, initial_state))
        self.confirmations = (
            (confirmation,) if isinstance(confirmation, bytes) else confirmation
        )
        self.writes: list[bytes] = []
        self.write_times: list[float] = []

    async def read_gatt_char(self, uuid: str) -> bytes:
        return await super().read_gatt_char(uuid)

    async def write_gatt_char(self, uuid: str, data: bytes, *, response=None) -> None:
        self.writes.append(bytes(data))
        self.write_times.append(asyncio.get_running_loop().time())
        assert self.callback is not None
        for confirmation in self.confirmations:
            self.callback(None, bytearray(confirmation))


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


async def _resolved(value):
    return value


if __name__ == "__main__":
    unittest.main()
