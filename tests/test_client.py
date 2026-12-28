import unittest

from custom_components.panasonic_papagz_ble.client import (
    MissingIdentityError,
    PapagzClient,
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


class PapagzClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_reads_through_real_protocol_path_using_fake_gatt(self) -> None:
        transport = FakeGattTransport(frames=(B1, A1))

        client = PapagzClient(
            address="route-address",
            device=object(),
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

    async def test_missing_identity_fails_instead_of_using_ble_address(self) -> None:
        transport = FakeGattTransport(frames=(A1,))
        client = PapagzClient(
            address="transient-address",
            device=object(),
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
