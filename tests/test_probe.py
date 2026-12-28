import unittest

from custom_components.panasonic_papagz_ble.protocol import CommandIntent
from custom_components.panasonic_papagz_ble.probe import (
    INDICATE_CHARACTERISTIC_UUID,
    READ_CHARACTERISTIC_UUID,
    WRITE_CHARACTERISTIC_UUID,
    LiveWriteAuthorization,
    ProbeWriteGuardError,
    build_parser,
    build_restoration_plan,
    discover_papagz,
    probe_air_conditioner,
    write_air_conditioner,
    write_temperature_air_conditioner,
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


class FakeAdvertisement:
    def __init__(self, local_name: str, rssi: int) -> None:
        self.local_name = local_name
        self.rssi = rssi


class FakeDevice:
    def __init__(self, address: str, name: str) -> None:
        self.address = address
        self.name = name


class FakeScanner:
    async def discover(self, **_kwargs: object):
        first = (FakeDevice("uuid-first", "PAPAGZ#"), FakeAdvertisement("PAPAGZ#", -70))
        second = (
            FakeDevice("uuid-second", "PAPAGZ-CS-Y18KT10N"),
            FakeAdvertisement("PAPAGZ-CS-Y18KT10N", -40),
        )
        unrelated = (FakeDevice("speaker", "Speaker"), FakeAdvertisement("Speaker", -20))
        return {"uuid-first": first, "uuid-second": second, "speaker": unrelated}


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovers_only_papagz_and_sorts_by_signal(self) -> None:
        matches = await discover_papagz(FakeScanner(), timeout=1.0)

        self.assertEqual([match.address for match in matches], ["uuid-second", "uuid-first"])
        self.assertEqual([match.local_name for match in matches], ["PAPAGZ-CS-Y18KT10N", "PAPAGZ#"])


class FakeClient:
    def __init__(self) -> None:
        self.started_uuid: str | None = None
        self.read_uuid: str | None = None
        self.stopped_uuid: str | None = None
        self.callback = None
        self.connected = False
        self.disconnected = False
        self.write_calls: list[object] = []

    async def __aenter__(self):
        self.connected = True
        return self

    async def __aexit__(self, *_args: object) -> None:
        self.disconnected = True

    async def start_notify(self, uuid: str, callback) -> None:
        self.started_uuid = uuid
        self.callback = callback

    async def read_gatt_char(self, uuid: str) -> bytes:
        self.read_uuid = uuid
        assert self.callback is not None
        self.callback(None, bytearray(B1))
        self.callback(None, bytearray(A1))
        return b"0,83,228,46,0,0"

    async def stop_notify(self, uuid: str) -> None:
        self.stopped_uuid = uuid

    async def write_gatt_char(self, *_args: object, **_kwargs: object) -> None:
        self.write_calls.append((_args, _kwargs))
        raise AssertionError("the read-only probe must never write")


class ProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_restoration_plan_preserves_original_power_exactly(self) -> None:
        match = (await discover_papagz(FakeScanner(), timeout=1.0))[0]
        original = await probe_air_conditioner(
            match,
            ble_client_factory=lambda *_args, **_kwargs: OffFakeClient(),
            indication_timeout=0.1,
        )

        plan = build_restoration_plan(original, 21)

        self.assertFalse(plan.final_power)
        self.assertEqual(len(plan.commands), 2)
        self.assertIn("--write-temperature 19", plan.commands[0])
        self.assertIn("--confirm-original-power on", plan.commands[0])
        self.assertIn("--write-power off", plan.commands[1])
        self.assertIn("--confirm-original-temperature 19", plan.commands[1])
        self.assertIn("--confirm-original-power on", plan.commands[1])

    async def test_cli_is_read_only_until_every_write_opt_in_is_present(self) -> None:
        args = build_parser().parse_args([])

        self.assertFalse(args.allow_live_write)
        self.assertIsNone(args.write_temperature)
        self.assertIsNone(args.confirm_target)
        self.assertIsNone(args.confirm_original_temperature)
        self.assertIsNone(args.write_power)
        self.assertIsNone(args.confirm_original_power)

    async def test_reads_identity_capabilities_and_state_without_any_write(self) -> None:
        match = (await discover_papagz(FakeScanner(), timeout=1.0))[0]
        client = FakeClient()

        result = await probe_air_conditioner(
            match,
            ble_client_factory=lambda *_args, **_kwargs: client,
            indication_timeout=0.1,
            connect_timeout=0.1,
        )

        self.assertEqual(client.started_uuid, INDICATE_CHARACTERISTIC_UUID)
        self.assertEqual(client.read_uuid, READ_CHARACTERISTIC_UUID)
        self.assertEqual(client.stopped_uuid, INDICATE_CHARACTERISTIC_UUID)
        self.assertTrue(client.connected)
        self.assertTrue(client.disconnected)
        self.assertEqual(client.write_calls, [])
        self.assertEqual(result.identity.dev_id, "B812DAFA44CC_0900_CS-Y18KT10N")
        self.assertEqual(result.capabilities.temperature_step, 1.0)
        self.assertEqual(result.state.target_temperature, 19.0)

    async def test_live_write_requires_explicit_opt_in_before_connecting(self) -> None:
        match = (await discover_papagz(FakeScanner(), timeout=1.0))[0]
        original = await probe_air_conditioner(
            match,
            ble_client_factory=lambda *_args, **_kwargs: FakeClient(),
            indication_timeout=0.1,
        )
        client_factory_called = False

        def client_factory(*_args: object, **_kwargs: object) -> FakeClient:
            nonlocal client_factory_called
            client_factory_called = True
            return FakeClient()

        with self.assertRaisesRegex(ProbeWriteGuardError, "--allow-live-write"):
            await write_temperature_air_conditioner(
                match,
                original=original,
                target_temperature=21,
                authorization=LiveWriteAuthorization(
                    allow_live_write=False,
                    confirmed_target=original.identity.dev_id,
                    confirmed_original=CommandIntent(power=True, target_temperature=19),
                ),
                ble_client_factory=client_factory,
            )

        self.assertFalse(client_factory_called)

    async def test_live_write_rejects_fractional_temperature_units(self) -> None:
        class FractionalFakeClient(FakeClient):
            async def read_gatt_char(self, uuid: str) -> bytes:
                await super().read_gatt_char(uuid)
                return b"4,83,228,46,0,0"

        match = (await discover_papagz(FakeScanner(), timeout=1.0))[0]
        original = await probe_air_conditioner(
            match,
            ble_client_factory=lambda *_args, **_kwargs: FractionalFakeClient(),
            indication_timeout=0.1,
        )
        self.assertEqual(original.capabilities.temperature_step, 0.5)
        self.assertEqual(original.state.target_temperature, 9.5)
        client_factory_called = False

        def client_factory(*_args, **_kwargs):
            nonlocal client_factory_called
            client_factory_called = True
            return FakeWriteClient()

        with self.assertRaisesRegex(ProbeWriteGuardError, "fractional temperature step"):
            await write_temperature_air_conditioner(
                match,
                original=original,
                target_temperature=21,
                authorization=LiveWriteAuthorization(
                    allow_live_write=True,
                    confirmed_target=original.identity.dev_id,
                    confirmed_original=CommandIntent(
                        power=True,
                        target_temperature=original.state.target_temperature,
                    ),
                ),
                ble_client_factory=client_factory,
            )

        self.assertFalse(client_factory_called)

    async def test_live_write_rejects_original_power_disagreement_before_connecting(self) -> None:
        match = (await discover_papagz(FakeScanner(), timeout=1.0))[0]
        original = await probe_air_conditioner(
            match,
            ble_client_factory=lambda *_args, **_kwargs: FakeClient(),
            indication_timeout=0.1,
        )
        client_factory_called = False

        def client_factory(*_args, **_kwargs):
            nonlocal client_factory_called
            client_factory_called = True
            return FakeWriteClient()

        with self.assertRaisesRegex(ProbeWriteGuardError, "confirmed original state"):
            await write_temperature_air_conditioner(
                match,
                original=original,
                target_temperature=21,
                authorization=LiveWriteAuthorization(
                    allow_live_write=True,
                    confirmed_target=original.identity.dev_id,
                    confirmed_original=CommandIntent(power=False, target_temperature=19),
                ),
                ble_client_factory=client_factory,
            )

        self.assertFalse(client_factory_called)

    async def test_live_write_rejects_target_or_original_disagreement_before_connecting(self) -> None:
        match = (await discover_papagz(FakeScanner(), timeout=1.0))[0]
        original = await probe_air_conditioner(
            match,
            ble_client_factory=lambda *_args, **_kwargs: FakeClient(),
            indication_timeout=0.1,
        )
        client_factory_called = False

        def client_factory(*_args: object, **_kwargs: object) -> FakeClient:
            nonlocal client_factory_called
            client_factory_called = True
            return FakeClient()

        with self.assertRaisesRegex(ProbeWriteGuardError, "confirmed target"):
            await write_temperature_air_conditioner(
                match,
                original=original,
                target_temperature=21,
                authorization=LiveWriteAuthorization(
                    allow_live_write=True,
                    confirmed_target="WRONG_TARGET",
                    confirmed_original=CommandIntent(power=True, target_temperature=19),
                ),
                ble_client_factory=client_factory,
            )
        with self.assertRaisesRegex(ProbeWriteGuardError, "original state"):
            await write_temperature_air_conditioner(
                match,
                original=original,
                target_temperature=21,
                authorization=LiveWriteAuthorization(
                    allow_live_write=True,
                    confirmed_target=original.identity.dev_id,
                    confirmed_original=CommandIntent(power=True, target_temperature=20),
                ),
                ble_client_factory=client_factory,
            )

        self.assertFalse(client_factory_called)

    async def test_explicitly_authorized_write_rechecks_live_original_before_one_write(self) -> None:
        match = (await discover_papagz(FakeScanner(), timeout=1.0))[0]
        original_client = FakeClient()
        original = await probe_air_conditioner(
            match,
            ble_client_factory=lambda *_args, **_kwargs: original_client,
            indication_timeout=0.1,
        )
        write_client = FakeWriteClient()

        result = await write_temperature_air_conditioner(
            match,
            original=original,
            target_temperature=21,
            authorization=LiveWriteAuthorization(
                allow_live_write=True,
                confirmed_target=original.identity.dev_id,
                confirmed_original=CommandIntent(power=True, target_temperature=19),
            ),
            ble_client_factory=lambda *_args, **_kwargs: write_client,
            indication_timeout=0.1,
        )

        self.assertEqual(
            write_client.write_calls,
            [(WRITE_CHARACTERISTIC_UUID, "a00c03b300011580000130d0000141")],
        )
        self.assertEqual(result.state.target_temperature, 21.0)
        self.assertTrue(write_client.disconnected)

    async def test_power_restoration_writes_one_exact_off_frame(self) -> None:
        class PowerOffClient(FakeWriteClient):
            async def write_gatt_char(self, uuid: str, data: bytes, *, response: bool) -> None:
                self.write_calls.append((uuid, bytes(data).hex()))
                assert self.callback is not None
                changed = A1.replace(bytes.fromhex("80000130"), bytes.fromhex("80000131"))
                self.callback(None, bytearray(changed))

        match = (await discover_papagz(FakeScanner(), timeout=1.0))[0]
        original = await probe_air_conditioner(
            match,
            ble_client_factory=lambda *_args, **_kwargs: FakeClient(),
            indication_timeout=0.1,
        )
        power_client = PowerOffClient()

        result = await write_air_conditioner(
            match,
            original=original,
            target_power=False,
            authorization=LiveWriteAuthorization(
                allow_live_write=True,
                confirmed_target=original.identity.dev_id,
                confirmed_original=CommandIntent(
                    power=True, target_temperature=19
                ),
            ),
            ble_client_factory=lambda *_args, **_kwargs: power_client,
            indication_timeout=0.1,
        )

        self.assertEqual(
            power_client.write_calls,
            [(WRITE_CHARACTERISTIC_UUID, "a0080280000131d0000141")],
        )
        self.assertFalse(result.state.power)

    async def test_changed_live_original_blocks_write_before_gatt_write(self) -> None:
        match = (await discover_papagz(FakeScanner(), timeout=1.0))[0]
        original = await probe_air_conditioner(
            match,
            ble_client_factory=lambda *_args, **_kwargs: FakeClient(),
            indication_timeout=0.1,
        )
        changed_client = FakeWriteClient(initial_temperature=20)

        with self.assertRaisesRegex(ProbeWriteGuardError, "live original state changed"):
            await write_temperature_air_conditioner(
                match,
                original=original,
                target_temperature=21,
                authorization=LiveWriteAuthorization(
                    allow_live_write=True,
                    confirmed_target=original.identity.dev_id,
                    confirmed_original=CommandIntent(power=True, target_temperature=19),
                ),
                ble_client_factory=lambda *_args, **_kwargs: changed_client,
                indication_timeout=0.1,
            )

        self.assertEqual(changed_client.write_calls, [])
        self.assertTrue(changed_client.disconnected)


class OffFakeClient(FakeClient):
    async def read_gatt_char(self, uuid: str) -> bytes:
        await super().read_gatt_char(uuid)
        state = A1.replace(bytes.fromhex("80000130"), bytes.fromhex("80000131"))
        self.callback(None, bytearray(state))
        return b"0,83,228,46,0,0"


class FakeWriteClient(FakeClient):
    def __init__(self, *, initial_temperature: int = 19) -> None:
        super().__init__()
        self.initial_temperature = initial_temperature

    async def read_gatt_char(self, uuid: str) -> bytes:
        self.read_uuid = uuid
        assert self.callback is not None
        self.callback(None, bytearray(B1))
        state = A1.replace(
            bytes.fromhex("b3000113"),
            bytes.fromhex(f"b30001{self.initial_temperature:02x}"),
        )
        self.callback(None, bytearray(state))
        return b"0,83,228,46,0,0"

    async def write_gatt_char(self, uuid: str, data: bytes, *, response: bool) -> None:
        self.write_calls.append((uuid, bytes(data).hex()))
        assert self.callback is not None
        changed = A1.replace(bytes.fromhex("b3000113"), bytes.fromhex("b3000115"))
        self.callback(None, bytearray(changed))


if __name__ == "__main__":
    unittest.main()
