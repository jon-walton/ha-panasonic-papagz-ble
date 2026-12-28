import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest


class FakeDataUpdateCoordinator:
    def __class_getitem__(cls, _item):
        return cls

    def __init__(self, _hass, _logger, **kwargs) -> None:
        self.data = None
        self.update_interval = kwargs.get("update_interval")

    async def async_refresh(self) -> None:
        self.data = await self._async_update_data()


class FakeCoordinatorEntity:
    def __class_getitem__(cls, _item):
        return cls

    def __init__(self, coordinator) -> None:
        self.coordinator = coordinator


class FakeClimateEntity:
    _attr_supported_features = 0

    @property
    def current_temperature(self):
        return None


class HVACMode:
    OFF = "off"
    AUTO = "auto"
    COOL = "cool"
    HEAT = "heat"
    DRY = "dry"
    FAN_ONLY = "fan_only"


class ClimateEntityFeature:
    TARGET_TEMPERATURE = 1

    def __new__(cls, value):
        return value


class UnitOfTemperature:
    CELSIUS = "°C"


if "homeassistant" not in sys.modules:
    modules = {
        "homeassistant": ModuleType("homeassistant"),
        "homeassistant.config_entries": ModuleType("homeassistant.config_entries"),
        "homeassistant.core": ModuleType("homeassistant.core"),
        "homeassistant.exceptions": ModuleType("homeassistant.exceptions"),
        "homeassistant.helpers": ModuleType("homeassistant.helpers"),
        "homeassistant.helpers.update_coordinator": ModuleType(
            "homeassistant.helpers.update_coordinator"
        ),
        "homeassistant.components": ModuleType("homeassistant.components"),
        "homeassistant.components.climate": ModuleType("homeassistant.components.climate"),
        "homeassistant.components.climate.const": ModuleType(
            "homeassistant.components.climate.const"
        ),
        "homeassistant.const": ModuleType("homeassistant.const"),
    }

    class FakeAbortFlow(Exception):
        def __init__(self, result) -> None:
            self.result = result

    class FakeConfigFlow:
        configured_entries = []

        def __init_subclass__(cls, **_kwargs) -> None:
            super().__init_subclass__()

        def __init__(self) -> None:
            self.hass = None
            self._unique_id = None

        async def async_set_unique_id(self, unique_id: str) -> None:
            self._unique_id = unique_id

        def _abort_if_unique_id_configured(self, updates, **_kwargs) -> None:
            for entry in self.configured_entries:
                if entry.unique_id == self._unique_id:
                    entry.data.update(updates)
                    raise FakeAbortFlow(
                        {
                            "type": "abort",
                            "reason": "already_configured",
                            "updates": updates,
                        }
                    )

        def async_create_entry(self, *, title, data):
            return {"type": "create_entry", "title": title, "data": data}

        def async_abort(self, *, reason):
            return {"type": "abort", "reason": reason}

    modules["homeassistant.config_entries"].ConfigFlow = FakeConfigFlow
    modules["homeassistant.config_entries"].ConfigEntry = object
    modules["homeassistant.core"].HomeAssistant = object
    modules["homeassistant.exceptions"].ConfigEntryNotReady = RuntimeError
    modules["homeassistant.helpers.update_coordinator"].DataUpdateCoordinator = (
        FakeDataUpdateCoordinator
    )
    modules["homeassistant.helpers.update_coordinator"].CoordinatorEntity = (
        FakeCoordinatorEntity
    )
    modules["homeassistant.helpers.update_coordinator"].UpdateFailed = RuntimeError
    modules["homeassistant.components.climate"].ClimateEntity = FakeClimateEntity
    modules["homeassistant.components.climate.const"].ClimateEntityFeature = ClimateEntityFeature
    modules["homeassistant.components.climate.const"].HVACMode = HVACMode
    modules["homeassistant.const"].UnitOfTemperature = UnitOfTemperature
    modules["homeassistant.const"].Platform = SimpleNamespace(CLIMATE="climate")
    sys.modules.update(modules)


from custom_components.panasonic_papagz_ble.client import PapagzClient  # noqa: E402
from custom_components.panasonic_papagz_ble.config_flow import PAPAGZConfigFlow  # noqa: E402
from custom_components.panasonic_papagz_ble.coordinator import PAPAGZCoordinator  # noqa: E402
from custom_components.panasonic_papagz_ble.climate import PAPAGZClimate  # noqa: E402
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
A1_OFF = A1.replace(bytes.fromhex("80000130"), bytes.fromhex("80000131"))


def b1_for(dev_id: str) -> bytes:
    payload = json.dumps({"DevID": dev_id}, separators=(",", ":")).encode()
    return bytes((0xB1, len(payload), 1)) + payload


class DiscoveryGatt:
    def __init__(self, frames: tuple[bytes, ...]) -> None:
        self.frames = frames
        self.callback = None

    async def start_notify(self, _uuid, callback) -> None:
        self.callback = callback

    async def read_gatt_char(self, _uuid) -> bytes:
        for frame in self.frames:
            self.callback(None, bytearray(frame))
        return b"0,83,228,46,0,0"

    async def stop_notify(self, _uuid) -> None:
        pass

    async def disconnect(self) -> None:
        pass


class ConfigFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_creates_dev_id_entry_after_fake_gatt_read(self) -> None:
        flow = PAPAGZConfigFlow()
        flow.hass = SimpleNamespace()
        transport = DiscoveryGatt((B1, A1))

        def client_factory(**kwargs):
            return PapagzClient(
                **kwargs,
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            )

        flow._client_factory = client_factory
        result = await flow.async_step_bluetooth(
            SimpleNamespace(
                address="new-route",
                name="PAPAGZ-CS-Y18KT10N",
                device=object(),
                connectable=True,
            )
        )

        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(flow._unique_id, "B812DAFA44CC_0900_CS-Y18KT10N")
        self.assertEqual(result["data"]["dev_id"], "B812DAFA44CC_0900_CS-Y18KT10N")
        self.assertEqual(result["data"]["address"], "new-route")
        self.assertEqual(result["data"]["mac"], "B8:12:DA:FA:44:CC")
        self.assertEqual(result["data"]["category"], "0900")
        self.assertEqual(result["data"]["model"], "CS-Y18KT10N")

    async def test_discovery_without_b1_aborts_without_address_unique_id(self) -> None:
        flow = PAPAGZConfigFlow()
        flow.hass = SimpleNamespace()
        transport = DiscoveryGatt((A1,))
        flow._client_factory = lambda **kwargs: PapagzClient(
            **kwargs,
            connector=lambda *_args, **_kwargs: _resolved(transport),
            indication_timeout=0.01,
        )

        result = await flow.async_step_bluetooth(
            SimpleNamespace(
                address="unstable-route",
                name="PAPAGZ#",
                device=object(),
                connectable=True,
            )
        )

        self.assertEqual(result, {"type": "abort", "reason": "missing_identity"})
        self.assertIsNone(flow._unique_id)

    async def test_rediscovery_updates_address_for_existing_dev_id(self) -> None:
        FakeConfigFlow.configured_entries.clear()
        entry = SimpleNamespace(
            unique_id="B812DAFA44CC_0900_CS-Y18KT10N",
            data={"address": "old-route"},
        )
        FakeConfigFlow.configured_entries.append(entry)
        flow = PAPAGZConfigFlow()
        flow.hass = SimpleNamespace()
        transport = DiscoveryGatt((B1, A1))
        flow._client_factory = lambda **kwargs: PapagzClient(
            **kwargs,
            connector=lambda *_args, **_kwargs: _resolved(transport),
            indication_timeout=0.01,
        )

        with self.assertRaises(FakeAbortFlow) as raised:
            await flow.async_step_bluetooth(
                SimpleNamespace(
                    address="new-route",
                    name="PAPAGZ#",
                    device=object(),
                    connectable=True,
                )
            )

        self.assertEqual(raised.exception.result["reason"], "already_configured")
        self.assertEqual(entry.data["address"], "new-route")

    async def test_nonconnectable_discovery_is_rejected_before_gatt(self) -> None:
        flow = PAPAGZConfigFlow()
        flow._client_factory = lambda **_kwargs: self.fail("GATT should not be opened")

        result = await flow.async_step_bluetooth(
            SimpleNamespace(
                address="route",
                name="PAPAGZ-CZ",
                device=object(),
                connectable=False,
            )
        )

        self.assertEqual(result, {"type": "abort", "reason": "not_connectable"})


async def _resolved(value):
    return value


class CoordinatorAndClimateTests(unittest.IsolatedAsyncioTestCase):
    async def test_entries_have_independent_coordinator_state(self) -> None:
        first_transport = DiscoveryGatt((b1_for("AAAAAAAAAAAA_0900_CS-Y18KT10N"), A1))
        second_transport = DiscoveryGatt((b1_for("BBBBBBBBBBBB_0900_CS-Y18KT10N"), A1_OFF))
        first_coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                device=object(),
                connector=lambda *_args, **_kwargs: _resolved(first_transport),
                indication_timeout=0.01,
            ),
        )
        second_coordinator = PAPAGZCoordinator(
            None,
            "address-two",
            client=PapagzClient(
                address="address-two",
                device=object(),
                connector=lambda *_args, **_kwargs: _resolved(second_transport),
                indication_timeout=0.01,
            ),
        )

        await first_coordinator.async_refresh()
        await second_coordinator.async_refresh()

        self.assertEqual(first_coordinator.data.identity.dev_id, "AAAAAAAAAAAA_0900_CS-Y18KT10N")
        self.assertEqual(second_coordinator.data.identity.dev_id, "BBBBBBBBBBBB_0900_CS-Y18KT10N")
        self.assertTrue(first_coordinator.data.state.power)
        self.assertFalse(second_coordinator.data.state.power)
        self.assertIsNot(first_coordinator, second_coordinator)
        self.assertIsNot(first_coordinator.client, second_coordinator.client)

    async def test_climate_maps_confirmed_power_and_mode_values(self) -> None:
        cases = (
            (bytes.fromhex("80000131"), bytes.fromhex("b0000143"), HVACMode.OFF),
            (bytes.fromhex("80000130"), bytes.fromhex("b0000141"), HVACMode.AUTO),
            (bytes.fromhex("80000130"), bytes.fromhex("b0000142"), HVACMode.COOL),
            (bytes.fromhex("80000130"), bytes.fromhex("b0000143"), HVACMode.HEAT),
            (bytes.fromhex("80000130"), bytes.fromhex("b0000144"), HVACMode.DRY),
            (bytes.fromhex("80000130"), bytes.fromhex("b0000145"), HVACMode.FAN_ONLY),
        )
        for power, mode, expected in cases:
            with self.subTest(expected=expected):
                frame = A1.replace(bytes.fromhex("80000130"), power).replace(
                    bytes.fromhex("b0000143"), mode
                )
                transport = DiscoveryGatt((b1_for("AAAAAAAAAAAA_0900_CS-Y18KT10N"), frame))
                coordinator = PAPAGZCoordinator(
                    None,
                    "address-one",
                    client=PapagzClient(
                        address="address-one",
                        device=object(),
                        connector=lambda *_args, **_kwargs: _resolved(transport),
                        indication_timeout=0.01,
                    ),
                )
                await coordinator.async_refresh()

                self.assertEqual(PAPAGZClimate(coordinator).hvac_mode, expected)

    async def test_read_only_climate_exposes_confirmed_state_and_temperature_metadata(self) -> None:
        transport = DiscoveryGatt((b1_for("AAAAAAAAAAAA_0900_CS-Y18KT10N"), A1))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        self.assertEqual(entity.unique_id, "AAAAAAAAAAAA_0900_CS-Y18KT10N")
        self.assertEqual(entity.hvac_mode, HVACMode.HEAT)
        self.assertEqual(
            entity.hvac_modes,
            [HVACMode.OFF, HVACMode.AUTO, HVACMode.COOL, HVACMode.HEAT, HVACMode.DRY, HVACMode.FAN_ONLY],
        )
        self.assertEqual(entity.target_temperature, 19.0)
        self.assertEqual(entity.min_temp, 16.0)
        self.assertEqual(entity.max_temp, 30.0)
        self.assertEqual(entity.target_temperature_step, 1.0)
        self.assertIsNone(entity.current_temperature)
        self.assertFalse(entity.supported_features & ClimateEntityFeature.TARGET_TEMPERATURE)

    def test_manifest_has_connectable_bluetooth_variants_and_hacs_metadata(self) -> None:
        root = Path(__file__).parents[1]
        manifest = json.loads((root / "custom_components/panasonic_papagz_ble/manifest.json").read_text())

        self.assertTrue(manifest["config_flow"])
        self.assertTrue({rule["local_name"] for rule in manifest["bluetooth"]} >= {
            "PAPAGZ-CS*",
            "PAPAGZ-CZ*",
            "PAPAGZ#*",
        })
        self.assertTrue(all(rule["connectable"] for rule in manifest["bluetooth"]))
        self.assertTrue((root / "hacs.json").is_file())


if __name__ == "__main__":
    unittest.main()
