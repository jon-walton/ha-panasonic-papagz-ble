import unittest

from custom_components.panasonic_papagz_ble.probe import (
    INDICATE_CHARACTERISTIC_UUID,
    READ_CHARACTERISTIC_UUID,
    discover_papagz,
    probe_air_conditioner,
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
    async def test_reads_identity_capabilities_and_state_without_any_write(self) -> None:
        match = (await discover_papagz(FakeScanner(), timeout=1.0))[0]
        client = FakeClient()

        result = await probe_air_conditioner(
            match,
            client_factory=lambda *_args, **_kwargs: client,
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


if __name__ == "__main__":
    unittest.main()
