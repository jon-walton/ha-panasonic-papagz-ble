import asyncio
from datetime import timedelta
from enum import IntFlag
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch


class FakeDataUpdateCoordinator:
    def __class_getitem__(cls, _item):
        return cls

    def __init__(self, _hass, _logger, **kwargs) -> None:
        self.data = None
        self.update_interval = kwargs.get("update_interval")
        self._listeners = []
        self.shutdown_called = False

    async def async_shutdown(self) -> None:
        self.shutdown_called = True

    async def async_refresh(self) -> None:
        self.data = await self._async_update_data()
        self.async_update_listeners()

    def async_add_listener(self, listener, *, context=None):
        self._listeners.append(listener)

        def remove() -> None:
            self._listeners.remove(listener)

        return remove

    def async_update_listeners(self) -> None:
        for listener in list(self._listeners):
            listener()

    async def async_config_entry_first_refresh(self) -> None:
        await self.async_refresh()

    def async_set_updated_data(self, data) -> None:
        self.data = data
        self.async_update_listeners()


class FakeEntity:
    _attr_has_entity_name = False
    _attr_name = None
    _attr_icon = None
    _attr_translation_key = None
    _attr_unique_id = None
    _attr_device_info = None
    _attr_entity_category = None
    _attr_available = True

    @property
    def has_entity_name(self):
        return self._attr_has_entity_name

    @property
    def name(self):
        return self._attr_name

    @property
    def icon(self):
        return self._attr_icon

    @property
    def translation_key(self):
        return self._attr_translation_key

    @property
    def unique_id(self):
        return self._attr_unique_id

    @property
    def device_info(self):
        return self._attr_device_info

    @property
    def entity_category(self):
        return self._attr_entity_category

    @property
    def available(self):
        return self._attr_available


class FakeCoordinatorEntity(FakeEntity):
    def __class_getitem__(cls, _item):
        return cls

    def __init__(self, coordinator) -> None:
        self.coordinator = coordinator


class FakeClimateEntity(FakeEntity):
    _attr_supported_features = 0
    _attr_hvac_modes = []
    _attr_min_temp = 7.0
    _attr_max_temp = 35.0
    _attr_target_temperature_step = None
    _attr_current_temperature = None
    _attr_native_temperature_unit = None

    @property
    def supported_features(self):
        return self._attr_supported_features

    @property
    def hvac_modes(self):
        return self._attr_hvac_modes

    @property
    def min_temp(self):
        return self._attr_min_temp

    @property
    def max_temp(self):
        return self._attr_max_temp

    @property
    def target_temperature_step(self):
        return self._attr_target_temperature_step

    @property
    def current_temperature(self):
        return self._attr_current_temperature

    @property
    def native_temperature_unit(self):
        return self._attr_native_temperature_unit


class FakeButtonEntity(FakeEntity):
    pass


class FakeSwitchEntity(FakeEntity):
    pass


class FakeBinarySensorEntity(FakeEntity):
    _attr_device_class = None

    @property
    def device_class(self):
        return self._attr_device_class


class FakeSensorEntity(FakeEntity):
    _attr_device_class = None
    _attr_state_class = None
    _attr_native_unit_of_measurement = None

    @property
    def device_class(self):
        return self._attr_device_class

    @property
    def state_class(self):
        return self._attr_state_class

    @property
    def native_unit_of_measurement(self):
        return self._attr_native_unit_of_measurement


class HVACMode:
    OFF = "off"
    AUTO = "auto"
    COOL = "cool"
    HEAT = "heat"
    DRY = "dry"
    FAN_ONLY = "fan_only"


class ClimateEntityFeature(IntFlag):
    TARGET_TEMPERATURE = 1
    TURN_ON = 2
    TURN_OFF = 4
    FAN_MODE = 8
    SWING_MODE = 16
    SWING_HORIZONTAL_MODE = 32
    PRESET_MODE = 64


class UnitOfTemperature:
    CELSIUS = "°C"


class EntityCategory:
    DIAGNOSTIC = "diagnostic"


class BinarySensorDeviceClass:
    PROBLEM = "problem"


class SensorDeviceClass:
    HUMIDITY = "humidity"


class SensorStateClass:
    MEASUREMENT = "measurement"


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
        "homeassistant.components.button": ModuleType("homeassistant.components.button"),
        "homeassistant.components.switch": ModuleType("homeassistant.components.switch"),
        "homeassistant.components.binary_sensor": ModuleType(
            "homeassistant.components.binary_sensor"
        ),
        "homeassistant.components.sensor": ModuleType("homeassistant.components.sensor"),
        "homeassistant.components.climate": ModuleType("homeassistant.components.climate"),
        "homeassistant.components.climate.const": ModuleType(
            "homeassistant.components.climate.const"
        ),
        "homeassistant.const": ModuleType("homeassistant.const"),
        "homeassistant.helpers.entity": ModuleType("homeassistant.helpers.entity"),
        "voluptuous": ModuleType("voluptuous"),
    }

    class FakeRequired:
        def __init__(self, key, *, default=None) -> None:
            self.key = key
            self.default = default

        def __hash__(self) -> int:
            return hash(self.key)

    class FakeSchema:
        def __init__(self, schema) -> None:
            self.schema = schema

    modules["voluptuous"].Required = FakeRequired
    modules["voluptuous"].Schema = FakeSchema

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

        def async_create_entry(self, *, title, data, options=None):
            return {
                "type": "create_entry",
                "title": title,
                "data": data,
                "options": options or {},
            }

        def async_abort(self, *, reason):
            return {"type": "abort", "reason": reason}

    class FakeOptionsFlow:
        def __init__(self) -> None:
            self.hass = None
            self.handler = None
            self._config_entry = None

        @property
        def config_entry(self):
            return self._config_entry

        def async_show_form(self, *, step_id, data_schema):
            return {
                "type": "form",
                "step_id": step_id,
                "data_schema": data_schema,
            }

        def async_create_entry(self, *, title="", data=None):
            return {"type": "create_entry", "title": title, "data": data}

    modules["homeassistant.config_entries"].ConfigFlow = FakeConfigFlow
    modules["homeassistant.config_entries"].OptionsFlow = FakeOptionsFlow
    modules["homeassistant.config_entries"].ConfigEntry = object
    modules["homeassistant.core"].HomeAssistant = object
    modules["homeassistant.exceptions"].ConfigEntryNotReady = RuntimeError
    modules["homeassistant.exceptions"].ConfigEntryError = type(
        "ConfigEntryError", (RuntimeError,), {}
    )
    modules["homeassistant.exceptions"].HomeAssistantError = type(
        "HomeAssistantError", (RuntimeError,), {}
    )
    modules["homeassistant.exceptions"].ServiceValidationError = type(
        "ServiceValidationError", (modules["homeassistant.exceptions"].HomeAssistantError,), {}
    )
    modules["homeassistant.helpers.update_coordinator"].DataUpdateCoordinator = (
        FakeDataUpdateCoordinator
    )
    modules["homeassistant.helpers.update_coordinator"].CoordinatorEntity = (
        FakeCoordinatorEntity
    )
    modules["homeassistant.helpers.update_coordinator"].UpdateFailed = RuntimeError
    modules["homeassistant.components.button"].ButtonEntity = FakeButtonEntity
    modules["homeassistant.components.switch"].SwitchEntity = FakeSwitchEntity
    modules["homeassistant.components.binary_sensor"].BinarySensorEntity = (
        FakeBinarySensorEntity
    )
    modules["homeassistant.components.binary_sensor"].BinarySensorDeviceClass = (
        BinarySensorDeviceClass
    )
    modules["homeassistant.components.sensor"].SensorEntity = FakeSensorEntity
    modules["homeassistant.components.sensor"].SensorDeviceClass = SensorDeviceClass
    modules["homeassistant.components.sensor"].SensorStateClass = SensorStateClass
    modules["homeassistant.components.climate"].ClimateEntity = FakeClimateEntity
    modules["homeassistant.components.climate.const"].ClimateEntityFeature = ClimateEntityFeature
    modules["homeassistant.components.climate.const"].HVACMode = HVACMode
    modules["homeassistant.const"].UnitOfTemperature = UnitOfTemperature
    modules["homeassistant.const"].PERCENTAGE = "%"
    modules["homeassistant.const"].Platform = SimpleNamespace(
        CLIMATE="climate",
        BUTTON="button",
        SWITCH="switch",
        BINARY_SENSOR="binary_sensor",
        SENSOR="sensor",
    )
    modules["homeassistant.helpers.entity"].EntityCategory = EntityCategory
    sys.modules.update(modules)


from custom_components.panasonic_papagz_ble import (  # noqa: E402
    async_migrate_entry,
    async_setup_entry,
    async_unload_entry,
)
from custom_components.panasonic_papagz_ble.client import PapagzClient  # noqa: E402
from custom_components.panasonic_papagz_ble.config_flow import (  # noqa: E402
    PAPAGZConfigFlow,
    PAPAGZOptionsFlow,
)
from custom_components.panasonic_papagz_ble.coordinator import (  # noqa: E402
    CommandConfirmation,
    CommandValidationError,
    CommandConfirmationStatus,
    PAPAGZCoordinator,
)
from custom_components.panasonic_papagz_ble.diagnostics import (  # noqa: E402
    async_get_config_entry_diagnostics,
)
from custom_components.panasonic_papagz_ble.discovery import async_discover_papagz  # noqa: E402
from custom_components.panasonic_papagz_ble.entity import PAPAGZCoordinatorEntity  # noqa: E402
from custom_components.panasonic_papagz_ble.button import PAPAGZRescanButton  # noqa: E402
from custom_components.panasonic_papagz_ble.climate import PAPAGZClimate  # noqa: E402
from custom_components.panasonic_papagz_ble.switch import (  # noqa: E402
    PAPAGZAuxHeatSwitch,
    PAPAGZIlluminationSwitch,
    PAPAGZNanoeSwitch,
)
from custom_components.panasonic_papagz_ble.binary_sensor import (  # noqa: E402
    PAPAGZFaultBinarySensor,
)
from custom_components.panasonic_papagz_ble.sensor import (  # noqa: E402
    PAPAGZFaultCodeSensor,
    PAPAGZHumiditySensor,
    async_setup_entry as async_setup_diagnostic_sensors,
)
from custom_components.panasonic_papagz_ble.protocol import (  # noqa: E402
    CommandIntent,
    FanMode,
    HvacMode,
    Identity,
    PresetMode,
    VanePosition,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError  # noqa: E402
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
A1_OFF = bytes.fromhex(
    "a177158000013184000a2a00000b01000000000088000142a0000141b0000143"
    "b30001130d0101431201030000006b0101006c0101016d0101006e010100"
    "6f0101007f011443532d3234000053e42e0000000a000000000000c0010100"
    "c1010100c4010100c80103000168c90103000168f201022000f4010141"
)
# Production-observed decoded tuples reconstructed in the complete captured A1
# envelope; the exact outgoing A0 frames are asserted separately below.
A1_ACTIVE_FAN_NANOE_ON = bytes.fromhex(
    "a177158000013084000a2a00000b01000000000088000142a0000141b0000145"
    "b30001130d0101431201030000006b0101006c0101016d0101006e010100"
    "6f0101007f011443532d3234000053e42e0000000a000000000000c0010100"
    "c1010100c4010101c80103000168c90103000168f201022000f4010141"
)
A1_ACTIVE_FAN_NANOE_OFF = bytes.fromhex(
    "a177158000013084000a2a00000b01000000000088000142a0000141b0000145"
    "b30001130d0101431201030000006b0101006c0101016d0101006e010100"
    "6f0101007f011443532d3234000053e42e0000000a000000000000c0010100"
    "c1010100c4010100c80103000168c90103000168f201020000f4010141"
)
A1_STANDALONE_OFF = bytes.fromhex(
    "a177158000013184000a2a00000b01000000000088000142a0000141b0000145"
    "b30001130d0101431201030000006b0101006c0101016d0101006e010100"
    "6f0101007f011443532d3234000053e42e0000000a000000000000c0010100"
    "c1010100c4010101c80103000168c90103000168f201022000f4010141"
)


def with_humidity(frame: bytes, raw: int) -> bytes:
    payload = frame[3:] + bytes.fromhex("7a0101") + bytes((raw,))
    return bytes((0xA1, len(payload), frame[2] + 1)) + payload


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


class BlockingPollGatt(DiscoveryGatt):
    """A GATT poll that remains in progress until the test releases it."""

    def __init__(self, *, initial_state: bytes) -> None:
        super().__init__((B1, initial_state))
        self.read_started = asyncio.Event()
        self.release = asyncio.Event()

    async def read_gatt_char(self, uuid: str) -> bytes:
        self.read_started.set()
        await self.release.wait()
        return await super().read_gatt_char(uuid)


class ControlGatt:
    def __init__(
        self,
        *,
        initial_state: bytes,
        confirmations: tuple[bytes, ...],
        b1: bytes = B1,
        write_error: Exception | None = None,
        capability_payload: bytes = b"0,83,228,46,0,0",
        confirmation_delay: float = 0.0,
        realistic_16_prop: bool = True,
    ) -> None:
        self.initial_state = initial_state
        self._current_state = initial_state
        self.full_confirmations = confirmations
        self.confirmations = (
            tuple(to_16_prop_a1(frame) for frame in confirmations)
            if realistic_16_prop
            else confirmations
        )
        self.b1 = b1
        self.write_error = write_error
        self.capability_payload = capability_payload
        self.confirmation_delay = confirmation_delay
        self.callback = None
        self.writes: list[tuple[str, bytes, bool | None]] = []

    async def start_notify(self, _uuid, callback) -> None:
        self.callback = callback

    async def read_gatt_char(self, _uuid) -> bytes:
        assert self.callback is not None
        self.callback(None, bytearray(self.b1))
        self.callback(None, bytearray(self._current_state))
        return self.capability_payload

    async def write_gatt_char(self, uuid: str, data: bytes, *, response: bool | None = None) -> None:
        self.writes.append((uuid, bytes(data), response))
        if self.write_error is not None:
            raise self.write_error
        if self.full_confirmations and self.full_confirmations[-1][:1] == b"\xa1":
            self._current_state = self.full_confirmations[-1]
        assert self.callback is not None
        if self.confirmation_delay > 0:
            loop = asyncio.get_running_loop()
            for frame in self.confirmations:
                loop.call_later(
                    self.confirmation_delay,
                    self.callback,
                    None,
                    bytearray(frame),
                )
            return
        for frame in self.confirmations:
            self.callback(None, bytearray(frame))

    async def stop_notify(self, _uuid) -> None:
        pass

    async def disconnect(self) -> None:
        pass


class ReadOnlyRescanGatt(DiscoveryGatt):
    """A discovery transport that records and rejects every possible write."""

    def __init__(self, frames: tuple[bytes, ...]) -> None:
        super().__init__(frames)
        self.writes: list[tuple[str, bytes, bool | None]] = []
        self.disconnected = False

    async def write_gatt_char(
        self, uuid: str, data: bytes, *, response: bool | None = None
    ) -> None:
        self.writes.append((uuid, bytes(data), response))
        raise AssertionError("manual rescan must never write")

    async def disconnect(self) -> None:
        self.disconnected = True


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
        self.assertEqual(result["title"], "Panasonic CS-Y18KT10N (44CC)")
        self.assertEqual(
            result["options"],
            {"beep_on_command": True, "protocol_diagnostics": False},
        )

    async def test_fractional_temperature_capability_is_not_exposed_by_discovery(self) -> None:
        class FractionalCapabilityGatt(DiscoveryGatt):
            async def read_gatt_char(self, _uuid) -> bytes:
                for frame in self.frames:
                    self.callback(None, bytearray(frame))
                return b"4,83,228,46,0,0"

        flow = PAPAGZConfigFlow()
        flow.hass = SimpleNamespace()
        transport = FractionalCapabilityGatt((B1, A1))
        flow._client_factory = lambda **kwargs: PapagzClient(
            **kwargs,
            connector=lambda *_args, **_kwargs: _resolved(transport),
            indication_timeout=0.01,
        )

        result = await flow.async_step_bluetooth(
            SimpleNamespace(
                address="route",
                name="PAPAGZ-CS-FRACTIONAL",
                device=object(),
                connectable=True,
            )
        )

        self.assertEqual(
            result, {"type": "abort", "reason": "unsupported_temperature_step"}
        )
        self.assertIsNone(flow._unique_id)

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

    async def test_migration_stores_default_beep_for_existing_entries(self) -> None:
        class FakeConfigEntries:
            def __init__(self) -> None:
                self.updated = []

            def async_update_entry(self, entry, **kwargs) -> None:
                self.updated.append((entry, kwargs))
                entry.options = kwargs["options"]
                entry.version = kwargs["version"]

        config_entries = FakeConfigEntries()
        entry = SimpleNamespace(version=1, options={})

        migrated = await async_migrate_entry(
            SimpleNamespace(config_entries=config_entries), entry
        )

        self.assertTrue(migrated)
        self.assertEqual(
            entry.options,
            {"beep_on_command": True, "protocol_diagnostics": False},
        )
        self.assertEqual(entry.version, 3)
        self.assertEqual(len(config_entries.updated), 1)

    async def test_migration_avoids_redundant_updates_and_backfills_legacy_entries(self) -> None:
        class FakeConfigEntries:
            def __init__(self) -> None:
                self.updated = []

            def async_update_entry(self, entry, **kwargs) -> None:
                self.updated.append((entry, kwargs))
                if "data" in kwargs:
                    entry.data = kwargs["data"]
                if "options" in kwargs:
                    entry.options = kwargs["options"]
                if "version" in kwargs:
                    entry.version = kwargs["version"]

        config_entries = FakeConfigEntries()
        current_entry = SimpleNamespace(
            version=3,
            unique_id="AABBCCDDEEFF_0A01_CS-Z25XKR",
            data={
                "address": "addr",
                "dev_id": "AABBCCDDEEFF_0A01_CS-Z25XKR",
                "mac": "AA:BB:CC:DD:EE:FF",
                "category": "0A01",
                "model": "CS-Z25XKR",
            },
            options={"beep_on_command": False, "protocol_diagnostics": True},
        )
        self.assertTrue(
            await async_migrate_entry(
                SimpleNamespace(config_entries=config_entries), current_entry
            )
        )
        self.assertEqual(config_entries.updated, [])

        legacy_entry = SimpleNamespace(
            version=1,
            unique_id="AABBCCDDEEFF_0A01_CS-Z25XKR",
            data={"address": "addr"},
            options={},
        )
        self.assertTrue(
            await async_migrate_entry(
                SimpleNamespace(config_entries=config_entries), legacy_entry
            )
        )
        self.assertEqual(len(config_entries.updated), 1)
        self.assertEqual(legacy_entry.version, 3)
        self.assertEqual(
            legacy_entry.data,
            {
                "address": "addr",
                "dev_id": "AABBCCDDEEFF_0A01_CS-Z25XKR",
                "mac": "AA:BB:CC:DD:EE:FF",
                "category": "0A01",
                "model": "CS-Z25XKR",
            },
        )
        self.assertEqual(
            legacy_entry.options,
            {"beep_on_command": True, "protocol_diagnostics": False},
        )

    async def test_setup_entry_parses_non_0900_category_and_rejects_missing_identity_with_config_entry_error(
        self,
    ) -> None:
        from homeassistant.exceptions import ConfigEntryError

        class RecordingCoordinator:
            def __init__(self, *_args, **kwargs) -> None:
                self.identity = kwargs["expected_identity"]
                self.data = None

            async def async_refresh(self) -> None:
                return None

        class FakeConfigEntries:
            async def async_forward_entry_setups(self, _entry, _platforms) -> None:
                return None

        hass = SimpleNamespace(
            data={},
            config_entries=FakeConfigEntries(),
            async_create_task=lambda coroutine: asyncio.create_task(coroutine),
        )
        entry = SimpleNamespace(
            entry_id="entry-non-0900",
            unique_id="AABBCCDDEEFF_0A01_CS-Z25XKR",
            data={"address": "address-one"},
            options={},
        )
        with patch(
            "custom_components.panasonic_papagz_ble.coordinator.PAPAGZCoordinator",
            RecordingCoordinator,
        ):
            self.assertTrue(await async_setup_entry(hass, entry))
        coordinator = hass.data["panasonic_papagz_ble"]["entry-non-0900"]
        self.assertEqual(
            coordinator.identity,
            Identity(
                dev_id="AABBCCDDEEFF_0A01_CS-Z25XKR",
                mac="AA:BB:CC:DD:EE:FF",
                category="0A01",
                model="CS-Z25XKR",
            ),
        )
        await coordinator.initial_refresh_task

        missing_identity_entry = SimpleNamespace(
            entry_id="entry-missing",
            unique_id=None,
            data={"address": "address-one"},
            options={},
        )
        with self.assertRaises(ConfigEntryError):
            await async_setup_entry(hass, missing_identity_entry)

        invalid_identity_entry = SimpleNamespace(
            entry_id="entry-invalid",
            unique_id="not-a-valid-devid",
            data={"address": "address-one"},
            options={},
        )
        with self.assertRaises(ConfigEntryError):
            await async_setup_entry(hass, invalid_identity_entry)

    async def test_options_flow_starts_on_and_saves_edits_without_gatt(self) -> None:
        entry = SimpleNamespace(options={"beep_on_command": True})
        flow = PAPAGZConfigFlow.async_get_options_flow(entry)
        self.assertIsNone(flow.config_entry)
        with self.assertRaises(AttributeError):
            flow.config_entry = entry
        flow._config_entry = entry

        form = await flow.async_step_init()

        fields = {
            marker.key: (marker.default, value)
            for marker, value in form["data_schema"].schema.items()
        }
        self.assertEqual(fields["beep_on_command"], (True, bool))
        self.assertEqual(fields["protocol_diagnostics"], (False, bool))

        result = await flow.async_step_init(
            {"beep_on_command": False, "protocol_diagnostics": True}
        )

        self.assertEqual(
            result,
            {
                "type": "create_entry",
                "title": "",
                "data": {
                    "beep_on_command": False,
                    "protocol_diagnostics": True,
                },
            },
        )

    async def test_entry_setup_does_not_wait_for_initial_ble_refresh(self) -> None:
        never_finishes = asyncio.Event()

        class BackgroundCoordinator:
            def __init__(self, *_args, **kwargs) -> None:
                self.identity = kwargs["expected_identity"]
                self.data = None

            async def async_refresh(self) -> None:
                await never_finishes.wait()

        class FakeConfigEntries:
            def __init__(self) -> None:
                self.platforms = None

            async def async_forward_entry_setups(self, _entry, platforms) -> None:
                self.platforms = platforms

        hass = SimpleNamespace(
            data={},
            config_entries=FakeConfigEntries(),
            async_create_task=lambda coroutine: asyncio.create_task(coroutine),
        )
        entry = SimpleNamespace(
            entry_id="entry-one",
            unique_id="B812DAFA44CC_0900_CS-Y18KT10N",
            data={
                "address": "address-one",
                "dev_id": "B812DAFA44CC_0900_CS-Y18KT10N",
                "mac": "B8:12:DA:FA:44:CC",
                "category": "0900",
                "model": "CS-Y18KT10N",
            },
            options={},
        )

        with patch(
            "custom_components.panasonic_papagz_ble.coordinator.PAPAGZCoordinator",
            BackgroundCoordinator,
        ):
            self.assertTrue(await asyncio.wait_for(async_setup_entry(hass, entry), 0.05))

        coordinator = hass.data["panasonic_papagz_ble"]["entry-one"]
        self.assertEqual(
            hass.config_entries.platforms,
            ("climate", "button", "switch", "binary_sensor", "sensor"),
        )
        self.assertFalse(coordinator.initial_refresh_task.done())
        coordinator.initial_refresh_task.cancel()

    async def test_unload_entry_shuts_down_coordinator_tasks_and_resets_coalesced_intent(self) -> None:
        never_finishes = asyncio.Event()

        async def blocked_discovery():
            await never_finishes.wait()
            if False:
                yield None

        coordinator = PAPAGZCoordinator(
            SimpleNamespace(),
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(DiscoveryGatt((B1, A1))),
                indication_timeout=0.01,
            ),
            command_coalesce_delay=1.0,
            expected_identity=Identity(
                dev_id="B812DAFA44CC_0900_CS-Y18KT10N",
                mac="B8:12:DA:FA:44:CC",
                category="0900",
                model="CS-Y18KT10N",
            ),
            config_entry=SimpleNamespace(entry_id="entry-one", data={}),
            discovery_factory=blocked_discovery,
        )
        coordinator.initial_refresh_task = asyncio.create_task(never_finishes.wait())
        write_task = asyncio.create_task(
            coordinator.async_write_command(CommandIntent(power=True))
        )
        rescan_task = asyncio.create_task(coordinator.async_rescan())
        await asyncio.sleep(0)

        class FakeConfigEntries:
            async def async_unload_platforms(self, _entry, _platforms) -> bool:
                return True

        entry = SimpleNamespace(entry_id="entry-one")
        hass = SimpleNamespace(
            data={"panasonic_papagz_ble": {"entry-one": coordinator}},
            config_entries=FakeConfigEntries(),
        )

        unloaded = await async_unload_entry(hass, entry)

        self.assertTrue(unloaded)
        self.assertTrue(coordinator.shutdown_called)
        self.assertNotIn("entry-one", hass.data["panasonic_papagz_ble"])
        self.assertTrue(coordinator.initial_refresh_task.cancelled())
        self.assertIsNone(coordinator._command_flush_task)
        self.assertIsNone(coordinator._rescan_task)
        self.assertEqual(coordinator._pending_intent, CommandIntent())
        with self.assertRaises(asyncio.CancelledError):
            await write_task
        with self.assertRaises(asyncio.CancelledError):
            await rescan_task

    async def test_unload_entry_unregisters_deferred_entity_listeners(self) -> None:
        coordinator = PAPAGZCoordinator(
            SimpleNamespace(),
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(DiscoveryGatt((B1, A1))),
                indication_timeout=0.01,
            ),
            expected_identity=Identity(
                dev_id="B812DAFA44CC_0900_CS-Y18KT10N",
                mac="B8:12:DA:FA:44:CC",
                category="0900",
                model="CS-Y18KT10N",
            ),
        )
        added_entities = []
        entry = SimpleNamespace(entry_id="entry-one")
        hass = SimpleNamespace(
            data={"panasonic_papagz_ble": {"entry-one": coordinator}},
            config_entries=SimpleNamespace(
                async_unload_platforms=lambda _entry, _platforms: _resolved(True)
            ),
        )
        await async_setup_diagnostic_sensors(hass, entry, added_entities.extend)
        self.assertEqual(len(coordinator._listeners), 1)

        unloaded = await async_unload_entry(hass, entry)

        self.assertTrue(unloaded)
        self.assertEqual(coordinator._listeners, [])

    async def test_unload_entry_tolerates_incomplete_setup_state(self) -> None:
        entry = SimpleNamespace(entry_id="missing-entry")
        hass = SimpleNamespace(
            data={},
            config_entries=SimpleNamespace(
                async_unload_platforms=lambda _entry, _platforms: _resolved(True)
            ),
        )

        self.assertTrue(await async_unload_entry(hass, entry))

        coordinator = PAPAGZCoordinator(
            SimpleNamespace(),
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(DiscoveryGatt((B1, A1))),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_shutdown()

    async def test_setup_entry_configures_session_linger_and_closes_on_unload(
        self,
    ) -> None:
        class BurstGatt(ControlGatt):
            def __init__(self) -> None:
                super().__init__(initial_state=A1_OFF, confirmations=(A1,))
                self.disconnected = False
                self.is_connected = True

            async def write_gatt_char(
                self, uuid: str, data: bytes, *, response: bool | None = None
            ) -> None:
                self.writes.append((uuid, bytes(data), response))
                next_frame = (
                    A1
                    if len(self.writes) == 1
                    else A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000142"))
                )
                self._current_state = next_frame
                self.callback(None, bytearray(to_16_prop_a1(next_frame)))

            async def disconnect(self) -> None:
                self.disconnected = True
                self.is_connected = False

        initial_transport = DiscoveryGatt((B1, A1_OFF))
        burst_transport = BurstGatt()
        transports = iter((initial_transport, burst_transport))
        captured_kwargs: dict[str, Any] = {}

        def client_factory(*, address, **kwargs):
            captured_kwargs.update(kwargs)
            return PapagzClient(
                address=address,
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(next(transports)),
                indication_timeout=0.01,
                **kwargs,
            )

        class FakeConfigEntries:
            async def async_forward_entry_setups(self, _entry, _platforms) -> None:
                pass

            async def async_unload_platforms(self, _entry, _platforms) -> bool:
                return True

        entry = SimpleNamespace(
            entry_id="entry-linger",
            unique_id="B812DAFA44CC_0900_CS-Y18KT10N",
            data={"address": "address-one"},
            options={"beep_on_command": True},
        )
        hass = SimpleNamespace(data={}, config_entries=FakeConfigEntries())

        with patch(
            "custom_components.panasonic_papagz_ble.coordinator.PapagzClient",
            side_effect=client_factory,
        ):
            self.assertTrue(await async_setup_entry(hass, entry))
            coordinator = hass.data["panasonic_papagz_ble"]["entry-linger"]
            await coordinator.initial_refresh_task

            self.assertEqual(captured_kwargs["session_linger_seconds"], 3.0)
            self.assertEqual(captured_kwargs["disconnect_cooldown"], 0.5)
            self.assertEqual(captured_kwargs["command_setup_attempts"], 4)

            climate = PAPAGZClimate(coordinator)
            await climate.async_turn_on()
            await climate.async_set_hvac_mode(HVACMode.COOL)

            self.assertEqual(len(burst_transport.writes), 2)
            self.assertFalse(burst_transport.disconnected)

            self.assertTrue(await async_unload_entry(hass, entry))
            self.assertTrue(burst_transport.disconnected)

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

    async def test_bluetooth_discovery_shares_route_serialization_when_runtime_data_exists(self) -> None:
        hass = SimpleNamespace(data={})
        blocking = BlockingPollGatt(initial_state=A1)
        active_client = PapagzClient(
            address="shared-route",
            hass=hass,
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(blocking),
            indication_timeout=0.05,
        )

        discovery_connected = asyncio.Event()
        discovery_transport = DiscoveryGatt((B1, A1))

        def discovery_connector(*_args, **_kwargs):
            discovery_connected.set()
            return _resolved(discovery_transport)

        flow = PAPAGZConfigFlow()
        flow.hass = hass
        flow._client_factory = lambda **kwargs: PapagzClient(
            **kwargs,
            connector=discovery_connector,
            indication_timeout=0.05,
        )

        poll_task = asyncio.create_task(active_client.async_read_snapshot())
        await blocking.read_started.wait()

        discovery_task = asyncio.create_task(
            flow.async_step_bluetooth(
                SimpleNamespace(
                    address="shared-route",
                    name="PAPAGZ-CS-Y18KT10N",
                    device=object(),
                    connectable=True,
                )
            )
        )
        await asyncio.sleep(0.01)
        self.assertFalse(discovery_connected.is_set())

        blocking.release.set()
        await poll_task
        result = await discovery_task

        self.assertTrue(discovery_connected.is_set())
        self.assertEqual(result["type"], "create_entry")


async def _resolved(value):
    return value


class ProtocolDiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_diagnostics_exclude_protocol_snapshots_and_entry_secrets(self) -> None:
        coordinator = PAPAGZCoordinator(
            None,
            "private-ble-address",
            client=PapagzClient(
                address="private-ble-address",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(
                    DiscoveryGatt((B1, A1))
                ),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entry = SimpleNamespace(
            entry_id="entry-one",
            unique_id="B812DAFA44CC_0900_CS-Y18KT10N",
            data={
                "address": "private-ble-address",
                "dev_id": "B812DAFA44CC_0900_CS-Y18KT10N",
                "deployment_secret": "do-not-export-this",
            },
            options={"protocol_diagnostics": False},
        )
        hass = SimpleNamespace(
            data={"panasonic_papagz_ble": {"entry-one": coordinator}},
            config={"unrelated_secret": "also-do-not-export-this"},
        )

        result = await async_get_config_entry_diagnostics(hass, entry)

        self.assertEqual(
            result,
            {"protocol_diagnostics": {"enabled": False}},
        )
        serialized = json.dumps(result)
        self.assertNotIn("B812DAFA44CC", serialized)
        self.assertNotIn("private-ble-address", serialized)
        self.assertNotIn("do-not-export-this", serialized)
        self.assertNotIn("also-do-not-export-this", serialized)

    async def test_enabled_diagnostics_include_latest_protocol_snapshot_and_confirmation(self) -> None:
        transports = iter(
            (
                DiscoveryGatt((B1, A1_OFF)),
                ControlGatt(initial_state=A1_OFF, confirmations=(with_humidity(A1, 37),)),
            )
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(next(transports)),
                indication_timeout=0.01,
            ),
            protocol_diagnostics_enabled=True,
        )
        await coordinator.async_refresh()
        await PAPAGZClimate(coordinator).async_turn_on()
        entry = SimpleNamespace(
            entry_id="entry-one",
            options={"protocol_diagnostics": True},
            data={"deployment_secret": "do-not-export-this"},
        )
        hass = SimpleNamespace(
            data={"panasonic_papagz_ble": {"entry-one": coordinator}}
        )

        result = await async_get_config_entry_diagnostics(hass, entry)

        protocol = result["protocol_diagnostics"]
        self.assertTrue(protocol["enabled"])
        self.assertIn("device-identifying", protocol["warning"])
        self.assertEqual(
            protocol["latest_capabilities"]["values"], [0, 83, 228, 46, 0, 0]
        )
        self.assertEqual(protocol["parsed_confirmed_state"]["mode"], "heat")
        self.assertTrue(protocol["parsed_confirmed_state"]["power"])
        self.assertEqual(protocol["parsed_confirmed_state"]["humidity"], 37)
        self.assertEqual(protocol["known_epcs"]["8000"], "30")
        self.assertEqual(protocol["known_epcs"]["F201"], "2000")
        self.assertEqual(protocol["unknown_epcs"], {})
        self.assertEqual(
            protocol["command_confirmation"],
            {
                "status": "confirmed",
                "write_attempted": True,
                "expected": {"power": True},
            },
        )
        serialized = json.dumps(result)
        self.assertNotIn("do-not-export-this", serialized)
        self.assertNotIn("B812DAFA44CC", serialized)
        self.assertNotIn("address-one", serialized)

    async def test_command_diagnostics_include_every_intent_field(self) -> None:
        illumination_dim = A1.replace(
            bytes.fromhex("c1010100"), bytes.fromhex("c1010101")
        )
        transport = ControlGatt(initial_state=A1, confirmations=(illumination_dim,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        await coordinator.async_write_command(
            CommandIntent(
                power=True,
                mode=HvacMode.HEAT,
                target_temperature=19,
                fan=FanMode.AUTO,
                vertical_vane=VanePosition.POS_1,
                horizontal_vane=VanePosition.CENTER,
                preset=PresetMode.NONE,
                nanoe=True,
                alone_nanoe=False,
                illumination=False,
                aux_heat=True,
            )
        )

        self.assertEqual(
            transport.writes[0][1],
            bytes.fromhex(
                "a0390e"
                "6f0101006e0101006d010100b3000113a0000141"
                "f40101410d01014380000130b00001436c010101"
                "f201022000c4010100c1010101d0000141"
            ),
        )
        confirmation = coordinator.last_command_confirmation
        self.assertIsInstance(confirmation, CommandConfirmation)
        self.assertIs(confirmation.status, CommandConfirmationStatus.CONFIRMED)
        with self.assertRaises(AttributeError):
            confirmation.status = CommandConfirmationStatus.FAILED
        self.assertEqual(
            confirmation.as_diagnostics(),
            {
                "status": "confirmed",
                "write_attempted": True,
                "expected": {
                    "power": True,
                    "mode": "heat",
                    "target_temperature": 19,
                    "fan": "auto",
                    "vertical_vane": "pos_1",
                    "horizontal_vane": "center",
                    "preset": "none",
                    "nanoe": True,
                    "alone_nanoe": False,
                    "illumination": False,
                    "aux_heat": True,
                },
            },
        )

    async def test_diagnostics_track_unconfirmed_then_later_poll_confirmation(self) -> None:
        transports = iter(
            (
                DiscoveryGatt((B1, A1_OFF)),
                ControlGatt(initial_state=A1_OFF, confirmations=(A1_OFF,)),
                DiscoveryGatt((B1, A1)),
            )
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(next(transports)),
                indication_timeout=0.01,
            ),
            protocol_diagnostics_enabled=True,
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)
        entry = SimpleNamespace(
            entry_id="entry-one", options={"protocol_diagnostics": True}
        )
        hass = SimpleNamespace(
            data={"panasonic_papagz_ble": {"entry-one": coordinator}}
        )

        with self.assertRaises(HomeAssistantError):
            await entity.async_turn_on()
        result = await async_get_config_entry_diagnostics(hass, entry)
        self.assertEqual(
            result["protocol_diagnostics"]["command_confirmation"]["status"],
            "unconfirmed",
        )

        await coordinator.async_refresh()
        result = await async_get_config_entry_diagnostics(hass, entry)
        self.assertEqual(
            result["protocol_diagnostics"]["command_confirmation"]["status"],
            "confirmed_by_later_poll",
        )

    async def test_enabled_diagnostics_keep_unknown_epcs_separate_without_entities(self) -> None:
        unknown_tlv = bytes.fromhex("fefe02abcd")
        body = A1[3:] + unknown_tlv
        frame_with_unknown = bytes((0xA1, len(body), A1[2] + 1)) + body
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(
                    DiscoveryGatt((B1, frame_with_unknown))
                ),
                indication_timeout=0.01,
            ),
            protocol_diagnostics_enabled=True,
        )
        await coordinator.async_refresh()
        entry = SimpleNamespace(
            entry_id="entry-one", options={"protocol_diagnostics": True}
        )
        hass = SimpleNamespace(
            data={"panasonic_papagz_ble": {"entry-one": coordinator}}
        )

        result = await async_get_config_entry_diagnostics(hass, entry)

        protocol = result["protocol_diagnostics"]
        self.assertNotIn("FEFE", protocol["known_epcs"])
        self.assertEqual(protocol["unknown_epcs"], {"FEFE": "ABCD"})
        self.assertNotIn("entities", protocol)

    async def test_novel_epc_values_are_debug_logged_once_only_while_option_is_enabled(self) -> None:
        changed = A1.replace(bytes.fromhex("c1010100"), bytes.fromhex("c1010101"))
        changed_again = changed.replace(
            bytes.fromhex("c1010101"), bytes.fromhex("c1010102")
        )
        transports = iter(
            (
                DiscoveryGatt((B1, A1)),
                DiscoveryGatt((B1, A1)),
                DiscoveryGatt((B1, changed)),
                DiscoveryGatt((B1, changed_again)),
                DiscoveryGatt((B1, changed_again)),
            )
        )
        enabled = True
        coordinator = PAPAGZCoordinator(
            None,
            "private-ble-address",
            client=PapagzClient(
                address="private-ble-address",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(next(transports)),
                indication_timeout=0.01,
            ),
            protocol_diagnostics_enabled=lambda: enabled,
        )

        with patch(
            "custom_components.panasonic_papagz_ble.coordinator._LOGGER.debug"
        ) as debug:
            await coordinator.async_refresh()
            initial_count = debug.call_count
            await coordinator.async_refresh()
            self.assertEqual(debug.call_count, initial_count)
            await coordinator.async_refresh()
            self.assertEqual(debug.call_count, initial_count + 1)
            enabled = False
            await coordinator.async_refresh()
            self.assertEqual(debug.call_count, initial_count + 1)
            enabled = True
            await coordinator.async_refresh()
            self.assertEqual(debug.call_count, initial_count + 2)

        messages = " ".join(str(call) for call in debug.call_args_list)
        self.assertIn("novel EPC", messages)
        self.assertNotIn("private-ble-address", messages)

    async def test_enabled_diagnostics_guard_against_missing_coordinator_on_failed_setup(
        self,
    ) -> None:
        entry = SimpleNamespace(
            entry_id="failed-entry",
            options={"protocol_diagnostics": True},
        )
        for hass in (
            SimpleNamespace(data={}),
            SimpleNamespace(data={"panasonic_papagz_ble": {}}),
        ):
            result = await async_get_config_entry_diagnostics(hass, entry)
            protocol = result["protocol_diagnostics"]
            self.assertTrue(protocol["enabled"])
            self.assertFalse(protocol["coordinator_available"])
            self.assertIsNone(protocol["latest_capabilities"])
            self.assertIsNone(protocol["parsed_confirmed_state"])
            self.assertEqual(protocol["known_epcs"], {})
            self.assertEqual(protocol["unknown_epcs"], {})
            self.assertIsNone(protocol["command_confirmation"])

    async def test_novel_epc_cache_is_bounded_for_ticking_properties(self) -> None:
        frames = [
            bytes((0xA1, len(A1[3:] + bytes.fromhex(f"fefe02{index:04x}")), A1[2] + 1))
            + A1[3:]
            + bytes.fromhex(f"fefe02{index:04x}")
            for index in range(300)
        ]
        transports = iter(DiscoveryGatt((B1, frame)) for frame in frames)
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(next(transports)),
                indication_timeout=0.01,
            ),
            protocol_diagnostics_enabled=True,
        )

        with patch("custom_components.panasonic_papagz_ble.coordinator._LOGGER.debug"):
            for _ in range(300):
                await coordinator.async_refresh()

        self.assertLessEqual(len(coordinator._seen_protocol_values), 256)


class CoordinatorAndClimateTests(unittest.IsolatedAsyncioTestCase):
    async def test_feature_switches_are_capability_gated_with_confirmed_state(self) -> None:
        from custom_components.panasonic_papagz_ble.switch import (
            PAPAGZAuxHeatSwitch,
            PAPAGZIlluminationSwitch,
            PAPAGZNanoeSwitch,
            async_setup_entry as async_setup_switches,
        )

        transport = DiscoveryGatt((B1, A1))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        added: list[list[object]] = []

        await async_setup_switches(
            SimpleNamespace(data={"panasonic_papagz_ble": {"entry-one": coordinator}}),
            SimpleNamespace(entry_id="entry-one"),
            lambda entities: added.extend([list(entities)]),
        )
        self.assertEqual(added, [])
        await coordinator.async_refresh()

        entities = [entity for batch in added for entity in batch]
        self.assertEqual(
            [type(entity) for entity in entities],
            [PAPAGZNanoeSwitch, PAPAGZIlluminationSwitch, PAPAGZAuxHeatSwitch],
        )
        self.assertEqual(
            [entity.unique_id for entity in entities],
            [
                "B812DAFA44CC_0900_CS-Y18KT10N_nanoex",
                "B812DAFA44CC_0900_CS-Y18KT10N_illumination",
                "B812DAFA44CC_0900_CS-Y18KT10N_aux_heat",
            ],
        )
        self.assertTrue(all(entity.device_info == entities[0].device_info for entity in entities))
        self.assertTrue(entities[0].is_on)
        self.assertTrue(entities[1].is_on)
        self.assertTrue(entities[2].is_on)
        self.assertTrue(all(entity.available for entity in entities))

    async def test_unsupported_feature_switches_are_not_created_after_setup(self) -> None:
        from custom_components.panasonic_papagz_ble.switch import async_setup_entry

        class UnsupportedFeatureGatt(DiscoveryGatt):
            async def read_gatt_char(self, _uuid) -> bytes:
                for frame in self.frames:
                    self.callback(None, bytearray(frame))
                return b"0,80,228,0,0,0"

        transport = UnsupportedFeatureGatt((B1, A1))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        added: list[list[object]] = []

        await async_setup_entry(
            SimpleNamespace(data={"panasonic_papagz_ble": {"entry-one": coordinator}}),
            SimpleNamespace(entry_id="entry-one"),
            lambda entities: added.extend([list(entities)]),
        )
        await coordinator.async_refresh()

        self.assertEqual(added, [])

    async def test_nanoex_normal_and_standalone_paths_write_exact_fake_gatt_frames(self) -> None:
        from custom_components.panasonic_papagz_ble.switch import PAPAGZNanoeSwitch

        normal_off = A1.replace(
            bytes.fromhex("f201022000"), bytes.fromhex("f201020000")
        )
        cases = (
            (
                "normal_on",
                normal_off,
                A1,
                True,
                "80000130b0000143f201022000c4010100",
            ),
            (
                "normal_off",
                A1,
                normal_off,
                False,
                "80000130b0000143f201020000c4010100",
            ),
            (
                "active_fan_marker_off",
                A1_ACTIVE_FAN_NANOE_ON,
                A1_ACTIVE_FAN_NANOE_OFF,
                False,
                "80000130b0000145f201020000c4010100",
            ),
            (
                "standalone_on",
                A1_OFF,
                A1_ACTIVE_FAN_NANOE_ON,
                True,
                "80000130b0000145f201022000c4010101",
            ),
            (
                "standalone_off",
                A1_STANDALONE_OFF,
                A1_STANDALONE_OFF,
                False,
                "80000131b0000145f201022000c4010101",
            ),
        )
        for beep in (True, False):
            for name, initial, confirmation, requested, prefix in cases:
                with self.subTest(beep=beep, path=name):
                    transport = ControlGatt(
                        initial_state=initial, confirmations=(confirmation,)
                    )
                    coordinator = PAPAGZCoordinator(
                        None,
                        "address-one",
                        client=PapagzClient(
                            address="address-one",
                            ble_device=object(),
                            connector=lambda *_args, **_kwargs: _resolved(transport),
                            indication_timeout=0.01,
                        ),
                        beep_on_command=beep,
                    )
                    await coordinator.async_refresh()
                    entity = PAPAGZNanoeSwitch(coordinator)

                    if requested:
                        await entity.async_turn_on()
                    else:
                        await entity.async_turn_off()

                    body = bytes.fromhex(prefix)
                    if beep:
                        expected = bytes((0xA0, len(body) + 4, 5)) + body + bytes.fromhex(
                            "d0000141"
                        )
                    else:
                        expected = bytes((0xA0, len(body), 4)) + body
                    self.assertEqual(
                        transport.writes,
                        [
                            (
                                "0000b006-0000-1000-8000-00805f9b34fb",
                                expected,
                                True,
                            )
                        ],
                    )
                    self.assertEqual(
                        entity.is_on,
                        requested and confirmation != A1_STANDALONE_OFF,
                    )

    async def test_illumination_and_aux_heat_write_exact_fake_gatt_frames(self) -> None:
        from custom_components.panasonic_papagz_ble.switch import (
            PAPAGZAuxHeatSwitch,
            PAPAGZIlluminationSwitch,
        )

        illumination_dim = A1_OFF.replace(
            bytes.fromhex("c1010100"), bytes.fromhex("c1010101")
        )
        aux_off = A1.replace(bytes.fromhex("6c010101"), bytes.fromhex("6c010100"))
        cases = (
            (PAPAGZIlluminationSwitch, "on", illumination_dim, A1_OFF, 0xC101, True),
            (PAPAGZIlluminationSwitch, "off", A1_OFF, illumination_dim, 0xC101, False),
            (PAPAGZAuxHeatSwitch, "on", aux_off, A1, 0x6C01, True),
            (PAPAGZAuxHeatSwitch, "off", A1, aux_off, 0x6C01, False),
        )
        for beep in (True, False):
            for entity_type, action, initial, confirmation, epc, requested in cases:
                with self.subTest(beep=beep, feature=entity_type.__name__, action=action):
                    transport = ControlGatt(
                        initial_state=initial, confirmations=(confirmation,)
                    )
                    coordinator = PAPAGZCoordinator(
                        None,
                        "address-one",
                        client=PapagzClient(
                            address="address-one",
                            ble_device=object(),
                            connector=lambda *_args, **_kwargs: _resolved(transport),
                            indication_timeout=0.01,
                        ),
                        beep_on_command=beep,
                    )
                    await coordinator.async_refresh()
                    entity = entity_type(coordinator)

                    if requested:
                        await entity.async_turn_on()
                    else:
                        await entity.async_turn_off()

                    raw_value = int(not requested) if epc == 0xC101 else int(requested)
                    body = epc.to_bytes(2, "big") + bytes((1, raw_value))
                    if beep:
                        expected = bytes((0xA0, 8, 2)) + body + bytes.fromhex(
                            "d0000141"
                        )
                    else:
                        expected = bytes((0xA0, 4, 1)) + body
                    self.assertEqual(transport.writes[0][1], expected)
                    self.assertEqual(entity.is_on, requested)

    async def test_feature_and_climate_intent_share_one_coalesced_transaction(self) -> None:
        from custom_components.panasonic_papagz_ble.switch import (
            PAPAGZIlluminationSwitch,
            PAPAGZNanoeSwitch,
        )

        initial = A1.replace(
            bytes.fromhex("f201022000"), bytes.fromhex("f201020000")
        ).replace(bytes.fromhex("c1010100"), bytes.fromhex("c1010101"))
        confirmation = A1.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000142")
        )
        transport = ControlGatt(initial_state=initial, confirmations=(confirmation,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
            command_coalesce_delay=0.01,
        )
        await coordinator.async_refresh()
        climate = PAPAGZClimate(coordinator)
        nanoe = PAPAGZNanoeSwitch(coordinator)
        illumination = PAPAGZIlluminationSwitch(coordinator)

        await asyncio.gather(
            climate.async_set_hvac_mode(HVACMode.COOL),
            nanoe.async_turn_on(),
            illumination.async_turn_on(),
        )

        self.assertEqual(
            transport.writes[0][1],
            bytes.fromhex(
                "a01d07b300011380000130b0000142"
                "f201022000c4010100c1010100d0000141"
            ),
        )
        self.assertEqual(climate.hvac_mode, HVACMode.COOL)
        self.assertTrue(nanoe.is_on)
        self.assertTrue(illumination.is_on)

    async def test_standalone_nanoex_coalesces_with_illumination(self) -> None:
        from custom_components.panasonic_papagz_ble.switch import (
            PAPAGZIlluminationSwitch,
            PAPAGZNanoeSwitch,
        )

        confirmation = A1.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000145")
        ).replace(bytes.fromhex("c4010100"), bytes.fromhex("c4010101"))
        initial = A1_OFF.replace(
            bytes.fromhex("c1010100"), bytes.fromhex("c1010101")
        )
        transport = ControlGatt(initial_state=initial, confirmations=(confirmation,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
            command_coalesce_delay=0.01,
        )
        await coordinator.async_refresh()
        nanoe = PAPAGZNanoeSwitch(coordinator)
        illumination = PAPAGZIlluminationSwitch(coordinator)

        await asyncio.gather(
            nanoe.async_turn_on(), illumination.async_turn_on()
        )

        self.assertEqual(
            transport.writes[0][1],
            bytes.fromhex(
                "a01906"
                "80000130b0000145f201022000c4010101c1010100d0000141"
            ),
        )
        self.assertTrue(nanoe.is_on)
        self.assertTrue(illumination.is_on)

    async def test_climate_mode_and_preset_exit_standalone_nanoex(self) -> None:
        standalone = A1.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000145")
        ).replace(bytes.fromhex("c4010100"), bytes.fromhex("c4010101"))
        normal_mode = standalone.replace(
            bytes.fromhex("b0000145"), bytes.fromhex("b0000142")
        ).replace(bytes.fromhex("c4010101"), bytes.fromhex("c4010100"))
        preset_none = standalone.replace(
            bytes.fromhex("c4010101"), bytes.fromhex("c4010100")
        )
        cases = (
            (
                "mode",
                lambda entity: entity.async_set_hvac_mode(HVACMode.COOL),
                normal_mode,
                "a01405b300011380000130b0000142c4010100d0000141",
            ),
            (
                "preset",
                lambda entity: entity.async_set_preset_mode("none"),
                preset_none,
                "a014056f0101006e0101006d010100c4010100d0000141",
            ),
        )
        for name, request, confirmation, expected in cases:
            with self.subTest(path=name):
                transport = ControlGatt(
                    initial_state=standalone, confirmations=(confirmation,)
                )
                coordinator = PAPAGZCoordinator(
                    None,
                    "address-one",
                    client=PapagzClient(
                        address="address-one",
                        ble_device=object(),
                        connector=lambda *_args, **_kwargs: _resolved(transport),
                        indication_timeout=0.01,
                    ),
                )
                await coordinator.async_refresh()

                await request(PAPAGZClimate(coordinator))

                self.assertEqual(transport.writes[0][1], bytes.fromhex(expected))
                self.assertFalse(coordinator.data.state.alone_nanoe)

    async def test_feature_switch_state_does_not_change_without_matching_a1(self) -> None:
        from custom_components.panasonic_papagz_ble.switch import PAPAGZNanoeSwitch

        transport = ControlGatt(initial_state=A1, confirmations=(A1,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZNanoeSwitch(coordinator)

        with self.assertRaisesRegex(
            HomeAssistantError, r"none matched: nanoe \(expected=False, got=True\)"
        ):
            await entity.async_turn_off()

        self.assertTrue(entity.is_on)
        self.assertTrue(coordinator.data.state.nanoe)
        self.assertEqual(len(transport.writes), 1)

    async def test_feature_entities_use_operational_state_and_heat_availability(self) -> None:
        from custom_components.panasonic_papagz_ble.switch import (
            PAPAGZAuxHeatSwitch,
            PAPAGZNanoeSwitch,
        )

        transport = DiscoveryGatt((B1, A1_OFF))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        self.assertFalse(PAPAGZNanoeSwitch(coordinator).is_on)
        aux_heat = PAPAGZAuxHeatSwitch(coordinator)
        self.assertFalse(aux_heat.available)
        self.assertFalse(aux_heat.is_on)

    async def test_nanoex_returns_false_when_power_off_and_f201_omitted(self) -> None:
        from custom_components.panasonic_papagz_ble.switch import PAPAGZNanoeSwitch

        transport = DiscoveryGatt((B1, without_epc(A1_OFF, 0xF201)))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        nanoex_switch = PAPAGZNanoeSwitch(coordinator)
        self.assertIs(nanoex_switch.is_on, False)

    async def test_16_prop_post_write_retains_switches_and_verifies_explicit_writes_with_delayed_indication(
        self,
    ) -> None:
        from custom_components.panasonic_papagz_ble.switch import (
            PAPAGZAuxHeatSwitch,
            PAPAGZIlluminationSwitch,
        )

        initial_with_humidity = with_humidity(A1, 48)
        heat_21_full = initial_with_humidity.replace(
            bytes.fromhex("b3000113"), bytes.fromhex("b3000115")
        )
        illum_off_full = heat_21_full.replace(
            bytes.fromhex("c1010100"), bytes.fromhex("c1010101")
        )
        transport = ControlGatt(
            initial_state=initial_with_humidity,
            confirmations=(heat_21_full,),
            confirmation_delay=0.01,
        )
        connector_calls = 0

        def connector(*_args, **_kwargs):
            nonlocal connector_calls
            connector_calls += 1
            return _resolved(transport)

        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=connector,
                indication_timeout=0.1,
            ),
            command_coalesce_delay=0.0,
        )
        await coordinator.async_refresh()
        connector_calls = 0

        climate = PAPAGZClimate(coordinator)
        aux_heat = PAPAGZAuxHeatSwitch(coordinator)
        illumination = PAPAGZIlluminationSwitch(coordinator)

        # 1. Heat temperature change confirms immediately on 16-prop delayed A1 (1 connection)
        await climate.async_set_temperature(temperature=21)
        self.assertEqual(connector_calls, 1)
        self.assertEqual(climate.native_target_temperature, 21.0)
        self.assertIs(aux_heat.is_on, True)
        self.assertIs(illumination.is_on, True)
        self.assertEqual(coordinator.data.state.humidity, 48)
        self.assertNotIn(0x6C01, coordinator.data.state.properties)
        self.assertNotIn(0xC101, coordinator.data.state.properties)

        # 2. Explicit illumination write verifies via single fresh-connection 0xB008 without replay
        transport.full_confirmations = (illum_off_full,)
        transport.confirmations = (to_16_prop_a1(illum_off_full),)
        connector_calls = 0
        writes_before = len(transport.writes)

        await illumination.async_turn_off()
        self.assertEqual(connector_calls, 2)
        self.assertEqual(len(transport.writes), writes_before + 1)
        self.assertIs(illumination.is_on, False)
        self.assertIs(aux_heat.is_on, True)

    async def test_aux_heat_rejects_coalesced_non_heat_mode_before_write(self) -> None:
        from custom_components.panasonic_papagz_ble.switch import PAPAGZAuxHeatSwitch

        transport = ControlGatt(initial_state=A1, confirmations=())
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
            command_coalesce_delay=0.01,
        )
        await coordinator.async_refresh()

        results = await asyncio.gather(
            PAPAGZClimate(coordinator).async_set_hvac_mode(HVACMode.COOL),
            PAPAGZAuxHeatSwitch(coordinator).async_turn_on(),
            return_exceptions=True,
        )

        self.assertTrue(all(isinstance(result, Exception) for result in results))
        self.assertTrue(any("confirmed Heat" in str(result) for result in results))
        self.assertEqual(transport.writes, [])

    async def test_fault_diagnostics_expose_confirmed_problem_and_decoded_code(self) -> None:
        faulty = A1.replace(
            bytes.fromhex("84000a2a00000b010000000000"),
            bytes.fromhex("84000a2a00000b010048313100"),
        ).replace(bytes.fromhex("88000142"), bytes.fromhex("88000141"))
        transports = iter((DiscoveryGatt((B1, A1)), DiscoveryGatt((B1, faulty))))

        async def connector(*_args, **_kwargs):
            return next(transports)

        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=connector,
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        fault = PAPAGZFaultBinarySensor(coordinator)
        code = PAPAGZFaultCodeSensor(coordinator)
        self.assertFalse(fault.is_on)
        self.assertEqual(code.native_value, "OK")

        await coordinator.async_refresh()

        self.assertTrue(fault.is_on)
        self.assertEqual(code.native_value, "H11")
        self.assertEqual(fault.entity_category, EntityCategory.DIAGNOSTIC)
        self.assertEqual(code.entity_category, EntityCategory.DIAGNOSTIC)
        self.assertEqual(fault.device_class, BinarySensorDeviceClass.PROBLEM)
        self.assertEqual(fault.unique_id, "B812DAFA44CC_0900_CS-Y18KT10N_fault")
        self.assertEqual(
            code.unique_id, "B812DAFA44CC_0900_CS-Y18KT10N_fault_code"
        )
        self.assertEqual(fault.device_info, code.device_info)
        self.assertEqual(
            fault.device_info["identifiers"],
            {("panasonic_papagz_ble", "B812DAFA44CC_0900_CS-Y18KT10N")},
        )
        self.assertTrue(fault.available)

    async def test_humidity_is_added_once_after_a_valid_confirmed_observation(self) -> None:
        transports = iter((
            DiscoveryGatt((B1, A1)),
            DiscoveryGatt((B1, with_humidity(A1, 0xFF))),
            DiscoveryGatt((B1, with_humidity(A1, 37))),
            DiscoveryGatt((B1, with_humidity(A1, 52))),
            DiscoveryGatt((B1, with_humidity(A1, 0xFF))),
            OSError("first failure"),
            OSError("second failure"),
            OSError("third failure"),
        ))

        async def connector(*_args, **_kwargs):
            outcome = next(transports)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=connector,
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        added: list[list[object]] = []

        await async_setup_diagnostic_sensors(
            SimpleNamespace(data={"panasonic_papagz_ble": {"entry-one": coordinator}}),
            SimpleNamespace(entry_id="entry-one"),
            lambda entities: added.extend([list(entities)]),
        )

        self.assertEqual(len(added[0]), 1)
        self.assertIsInstance(added[0][0], PAPAGZFaultCodeSensor)
        self.assertEqual(added[0][0].native_value, "OK")

        await coordinator.async_refresh()
        self.assertEqual(len(added), 1)

        await coordinator.async_refresh()
        self.assertEqual(len(added), 2)
        humidity = added[1][0]
        self.assertIsInstance(humidity, PAPAGZHumiditySensor)
        self.assertEqual(humidity.native_value, 37)
        self.assertEqual(humidity.native_unit_of_measurement, "%")
        self.assertEqual(humidity.device_class, SensorDeviceClass.HUMIDITY)
        self.assertEqual(humidity.state_class, SensorStateClass.MEASUREMENT)
        self.assertEqual(humidity.entity_category, EntityCategory.DIAGNOSTIC)
        self.assertEqual(
            humidity.unique_id, "B812DAFA44CC_0900_CS-Y18KT10N_humidity"
        )

        await coordinator.async_refresh()
        self.assertEqual(len(added), 2)
        self.assertEqual(humidity.native_value, 52)
        self.assertTrue(humidity.available)

        await coordinator.async_refresh()
        self.assertEqual(len(added), 2)
        self.assertIsNone(humidity.native_value)

        for failure_number in range(1, 4):
            with self.subTest(failure_number=failure_number):
                with self.assertRaises(RuntimeError):
                    await coordinator.async_refresh()
                self.assertEqual(humidity.available, failure_number < 3)


    async def test_climate_exposes_capability_derived_airflow_state_while_off(self) -> None:
        transport = DiscoveryGatt((B1, A1_OFF))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        entity = PAPAGZClimate(coordinator)

        self.assertEqual(entity.fan_mode, "auto")
        self.assertEqual(entity.swing_mode, "pos_1")
        self.assertEqual(entity.swing_horizontal_mode, "center")
        self.assertEqual(
            entity.fan_modes,
            ["auto", "quiet", "low", "medium", "high", "turbo"],
        )
        self.assertEqual(
            entity.swing_modes,
            ["auto", "swing", "pos_1", "pos_2", "pos_3", "pos_4", "pos_5", "stop"],
        )
        self.assertEqual(
            entity.swing_horizontal_modes,
            [
                "auto",
                "swing",
                "center",
                "far_left",
                "mid_left",
                "mid_right",
                "far_right",
                "wide",
                "stop",
            ],
        )
        self.assertTrue(entity.supported_features & ClimateEntityFeature.FAN_MODE)
        self.assertTrue(entity.supported_features & ClimateEntityFeature.SWING_MODE)
        self.assertTrue(
            entity.supported_features & ClimateEntityFeature.SWING_HORIZONTAL_MODE
        )

    async def test_climate_exposes_capability_derived_preset_modes(self) -> None:
        transport = DiscoveryGatt((B1, A1))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        entity = PAPAGZClimate(coordinator)

        self.assertEqual(
            entity.preset_modes,
            ["none", "boost", "sleep", "moist_cool"],
        )
        self.assertEqual(entity.preset_mode, "none")
        self.assertTrue(entity.supported_features & ClimateEntityFeature.PRESET_MODE)

    async def test_climate_preset_mode_is_clamped_to_active_preset_modes(self) -> None:
        fan_with_stale_boost = A1.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000145")
        ).replace(bytes.fromhex("6f010100"), bytes.fromhex("6f010101"))
        transport = DiscoveryGatt((B1, fan_with_stale_boost))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        entity = PAPAGZClimate(coordinator)
        self.assertEqual(entity.preset_modes, ["none", "sleep", "moist_cool"])
        self.assertEqual(entity.preset_mode, "none")
    async def test_missing_preset_epc_retains_last_confirmed_bit_without_raw_merge(self) -> None:
        sleep = A1.replace(bytes.fromhex("6d010100"), bytes.fromhex("6d010101"))
        omitted_sleep = without_epc(sleep, 0x6D01)
        transports = iter(
            (DiscoveryGatt((B1, sleep)), DiscoveryGatt((B1, omitted_sleep)))
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(next(transports)),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)
        self.assertEqual(entity.preset_mode, "sleep")

        await coordinator.async_refresh()

        self.assertEqual(entity.preset_mode, "sleep")
        self.assertNotIn(0x6D01, coordinator.data.state.properties)

    async def test_unsupported_airflow_services_fail_before_fake_gatt_write(self) -> None:
        transport = ControlGatt(
            initial_state=A1_OFF,
            confirmations=(),
            capability_payload=b"2,67,228,46,0,0",
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
            command_coalesce_delay=0.01,
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        self.assertEqual(entity.fan_modes, [])
        self.assertEqual(entity.swing_horizontal_modes, [])
        self.assertFalse(entity.supported_features & ClimateEntityFeature.FAN_MODE)
        self.assertFalse(
            entity.supported_features & ClimateEntityFeature.SWING_HORIZONTAL_MODE
        )
        with self.assertRaisesRegex(ServiceValidationError, "unsupported fan mode"):
            await entity.async_set_fan_mode("quiet")
        with self.assertRaisesRegex(ServiceValidationError, "unsupported horizontal"):
            await entity.async_set_swing_horizontal_mode("center")
        self.assertEqual(transport.writes, [])

    async def test_fan_change_while_confirmed_off_is_rejected_without_writing(self) -> None:
        transport = ControlGatt(initial_state=A1_OFF, confirmations=())
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
            command_coalesce_delay=0.01,
        )
        await coordinator.async_refresh()

        with self.assertRaisesRegex(ServiceValidationError, "confirmed off"):
            await PAPAGZClimate(coordinator).async_set_fan_mode("low")

        self.assertEqual(transport.writes, [])

    async def test_every_fan_mode_writes_complete_beep_and_silent_frames(self) -> None:
        cases = (
            ("auto", 0x41),
            ("quiet", 0x31),
            ("low", 0x32),
            ("medium", 0x34),
            ("high", 0x36),
            ("turbo", 0x37),
        )
        for beep in (True, False):
            for requested, raw in cases:
                with self.subTest(beep=beep, requested=requested):
                    confirmation = A1.replace(
                        bytes.fromhex("a0000141"), bytes((0xA0, 0, 1, raw))
                    )
                    transport = ControlGatt(
                        initial_state=A1, confirmations=(confirmation,)
                    )
                    coordinator = PAPAGZCoordinator(
                        None,
                        "address-one",
                        client=PapagzClient(
                            address="address-one",
                            ble_device=object(),
                            connector=lambda *_args, **_kwargs: _resolved(transport),
                            indication_timeout=0.01,
                        ),
                        beep_on_command=beep,
                    )
                    await coordinator.async_refresh()

                    await PAPAGZClimate(coordinator).async_set_fan_mode(requested)

                    payload = bytes((0xA0, 0, 1, raw)) + bytes.fromhex("80000130")
                    if beep:
                        expected = bytes((0xA0, 12, 3)) + payload + bytes.fromhex(
                            "d0000141"
                        )
                    else:
                        expected = bytes((0xA0, 8, 2)) + payload
                    self.assertEqual(transport.writes[0][1], expected)

    async def test_off_vane_write_waits_for_readback_that_preserves_power(self) -> None:
        requested = A1.replace(
            bytes.fromhex("f4010141"), bytes.fromhex("f4010147")
        )
        preserved_off = A1_OFF.replace(
            bytes.fromhex("f4010141"), bytes.fromhex("f4010147")
        )
        transport = ControlGatt(
            initial_state=A1_OFF, confirmations=(requested, preserved_off)
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
            command_coalesce_delay=0.01,
        )
        await coordinator.async_refresh()

        await PAPAGZClimate(coordinator).async_set_swing_mode("swing")

        self.assertFalse(coordinator.data.state.power)
        self.assertEqual(coordinator.data.state.vertical_vane.value, "swing")

    async def test_off_vane_readback_that_changes_power_is_not_confirmed(self) -> None:
        unexpected_on = A1.replace(
            bytes.fromhex("f4010141"), bytes.fromhex("f4010147")
        )
        transport = ControlGatt(initial_state=A1_OFF, confirmations=(unexpected_on,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
            command_coalesce_delay=0.01,
        )
        await coordinator.async_refresh()

        with self.assertRaisesRegex(
            HomeAssistantError, r"none matched: power \(expected=False, got=True\)"
        ):
            await PAPAGZClimate(coordinator).async_set_swing_mode("swing")

        self.assertFalse(coordinator.data.state.power)
        self.assertEqual(coordinator.data.state.vertical_vane.value, "pos_1")
        self.assertEqual(len(transport.writes), 1)

    async def test_every_vane_mode_preserves_off_with_complete_beep_and_silent_frames(self) -> None:
        vertical_cases = (
            ("auto", 0x46),
            ("swing", 0x47),
            ("pos_1", 0x41),
            ("pos_2", 0x44),
            ("pos_3", 0x43),
            ("pos_4", 0x45),
            ("pos_5", 0x42),
            ("stop", 0x40),
        )
        horizontal_cases = (
            ("auto", 0x40),
            ("swing", 0x44),
            ("center", 0x43),
            ("far_left", 0x42),
            ("mid_left", 0x6C),
            ("mid_right", 0x57),
            ("far_right", 0x41),
            ("wide", 0x61),
            ("stop", 0x45),
        )
        dimensions = (
            ("vertical", 0xF401, vertical_cases, "f4010141"),
            ("horizontal", 0x0D01, horizontal_cases, "0d010143"),
        )
        for beep in (True, False):
            for dimension, epc, cases, initial_hex in dimensions:
                for requested, raw in cases:
                    with self.subTest(
                        beep=beep, dimension=dimension, requested=requested
                    ):
                        initial_tlv = bytes.fromhex(initial_hex)
                        requested_tlv = epc.to_bytes(2, "big") + bytes((1, raw))
                        confirmation = A1_OFF.replace(initial_tlv, requested_tlv)
                        transport = ControlGatt(
                            initial_state=A1_OFF, confirmations=(confirmation,)
                        )
                        coordinator = PAPAGZCoordinator(
                            None,
                            "address-one",
                            client=PapagzClient(
                                address="address-one",
                                ble_device=object(),
                                connector=lambda *_args, **_kwargs: _resolved(transport),
                                indication_timeout=0.01,
                            ),
                            command_coalesce_delay=0.01,
                            beep_on_command=beep,
                        )
                        await coordinator.async_refresh()
                        entity = PAPAGZClimate(coordinator)

                        if dimension == "vertical":
                            await entity.async_set_swing_mode(requested)
                        else:
                            await entity.async_set_swing_horizontal_mode(requested)

                        if beep:
                            expected = (
                                bytes((0xA0, 8, 2))
                                + requested_tlv
                                + bytes.fromhex("d0000141")
                            )
                        else:
                            expected = bytes((0xA0, 4, 1)) + requested_tlv
                        self.assertEqual(transport.writes[0][1], expected)
                        self.assertFalse(entity.coordinator.data.state.power)


    async def test_boost_writes_exact_complete_heat_frame(self) -> None:
        confirmation = A1.replace(
            bytes.fromhex("6f010100"), bytes.fromhex("6f010101")
        )
        transport = ControlGatt(initial_state=A1, confirmations=(confirmation,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        await PAPAGZClimate(coordinator).async_set_preset_mode("boost")

        self.assertEqual(
            transport.writes[0][1],
            bytes.fromhex(
                "a02409"
                "b0000143b30001136c010101c4010100"
                "6f0101016e0101006d01010080000130d0000141"
            ),
        )
        self.assertEqual(coordinator.data.state.preset_mode.value, "boost")

    async def test_invalid_preset_state_paths_fail_before_fake_gatt_write(self) -> None:
        cases = (
            (A1_OFF, "boost", "confirmed active"),
            (
                A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000141")),
                "boost",
                "confirmed active",
            ),
            (
                A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000144")),
                "boost",
                "confirmed active",
            ),
            (
                A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000145")),
                "boost",
                "confirmed active",
            ),
            (
                A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000145")),
                "sleep",
                "fan-only",
            ),
        )
        for initial, preset, message in cases:
            with self.subTest(preset=preset, initial_mode=initial.hex()):
                transport = ControlGatt(initial_state=initial, confirmations=())
                coordinator = PAPAGZCoordinator(
                    None,
                    "address-one",
                    client=PapagzClient(
                        address="address-one",
                        ble_device=object(),
                        connector=lambda *_args, **_kwargs: _resolved(transport),
                        indication_timeout=0.01,
                    ),
                )
                await coordinator.async_refresh()

                with self.assertRaisesRegex(ServiceValidationError, message):
                    await PAPAGZClimate(coordinator).async_set_preset_mode(preset)

                self.assertEqual(transport.writes, [])

    async def test_boost_is_exposed_and_writable_only_for_its_capability_mode(self) -> None:
        cool = A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000142"))
        cases = (
            (b"0,83,132,46,0,0", cool, True),
            (b"0,83,132,46,0,0", A1, False),
            (b"0,83,68,46,0,0", cool, False),
            (b"0,83,68,46,0,0", A1, True),
        )
        for capability_payload, initial, supported in cases:
            with self.subTest(capability_payload=capability_payload, supported=supported):
                transport = ControlGatt(
                    initial_state=initial,
                    confirmations=(),
                    capability_payload=capability_payload,
                )
                coordinator = PAPAGZCoordinator(
                    None,
                    "address-one",
                    client=PapagzClient(
                        address="address-one",
                        ble_device=object(),
                        connector=lambda *_args, **_kwargs: _resolved(transport),
                        indication_timeout=0.01,
                    ),
                )
                await coordinator.async_refresh()
                entity = PAPAGZClimate(coordinator)

                self.assertEqual("boost" in entity.preset_modes, supported)
                if not supported:
                    with self.assertRaisesRegex(ServiceValidationError, "unsupported preset"):
                        await entity.async_set_preset_mode("boost")
                self.assertEqual(transport.writes, [])

    async def test_unsupported_preset_is_not_exposed_or_writable(self) -> None:
        transport = ControlGatt(
            initial_state=A1,
            confirmations=(),
            capability_payload=b"0,83,196,46,0,0",
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        self.assertNotIn("sleep", entity.preset_modes)
        with self.assertRaisesRegex(ServiceValidationError, "unsupported preset"):
            await entity.async_set_preset_mode("sleep")
        self.assertEqual(transport.writes, [])

    async def test_every_preset_path_writes_exact_beep_and_silent_frames(self) -> None:
        boost_cool_initial = A1.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000142")
        )
        boost_cool_confirmation = boost_cool_initial.replace(
            bytes.fromhex("6f010100"), bytes.fromhex("6f010101")
        )
        sleep_initial = A1_OFF
        sleep_confirmation = A1.replace(
            bytes.fromhex("6d010100"), bytes.fromhex("6d010101")
        ).replace(
            bytes.fromhex("a0000141"), bytes.fromhex("a0000131")
        ).replace(
            bytes.fromhex("c1010100"), bytes.fromhex("c1010101")
        )
        moist_confirmation = boost_cool_confirmation.replace(
            bytes.fromhex("6f010101"), bytes.fromhex("6f010100")
        ).replace(
            bytes.fromhex("6e010100"), bytes.fromhex("6e010101")
        )
        none_initial = sleep_confirmation

        cases = (
            (
                "boost_heat",
                "boost",
                A1,
                A1.replace(bytes.fromhex("6f010100"), bytes.fromhex("6f010101")),
                "a02008b0000143b30001136c010101c40101006f0101016e0101006d01010080000130",
            ),
            (
                "boost_cool",
                "boost",
                boost_cool_initial,
                boost_cool_confirmation,
                "a02008b0000142b30001136c010100c40101006f0101016e0101006d01010080000130",
            ),
            (
                "sleep_from_off",
                "sleep",
                sleep_initial,
                sleep_confirmation,
                "a018066d0101016f0101006e010100a000013180000130c1010101",
            ),
            (
                "moist_cool_from_off",
                "moist_cool",
                A1_OFF,
                moist_confirmation,
                "a0200880000130b00001426e0101016f0101006d010100c4010100b30001136c010100",
            ),
            (
                "none",
                "none",
                none_initial,
                A1,
                "a00c036f0101006e0101006d010100",
            ),
        )
        for beep in (True, False):
            for name, requested, initial, confirmation, expected_hex in cases:
                with self.subTest(beep=beep, preset=name):
                    transport = ControlGatt(
                        initial_state=initial, confirmations=(confirmation,)
                    )
                    coordinator = PAPAGZCoordinator(
                        None,
                        "address-one",
                        client=PapagzClient(
                            address="address-one",
                            ble_device=object(),
                            connector=lambda *_args, **_kwargs: _resolved(transport),
                            indication_timeout=0.01,
                        ),
                        beep_on_command=beep,
                    )
                    await coordinator.async_refresh()

                    await PAPAGZClimate(coordinator).async_set_preset_mode(requested)

                    expected = bytes.fromhex(expected_hex)
                    if beep:
                        expected = bytes(
                            (expected[0], expected[1] + 4, expected[2] + 1)
                        ) + expected[3:] + bytes.fromhex("d0000141")
                    self.assertEqual(transport.writes[0][1], expected)
                    if name == "sleep_from_off":
                        from custom_components.panasonic_papagz_ble.switch import (
                            PAPAGZIlluminationSwitch,
                        )

                        self.assertFalse(PAPAGZIlluminationSwitch(coordinator).is_on)

    async def test_preset_and_temperature_share_the_coordinator_transaction(self) -> None:
        confirmation = A1.replace(
            bytes.fromhex("6f010100"), bytes.fromhex("6f010101")
        ).replace(
            bytes.fromhex("b3000113"), bytes.fromhex("b3000115")
        )
        transport = ControlGatt(initial_state=A1, confirmations=(confirmation,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
            command_coalesce_delay=0.01,
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        await asyncio.gather(
            entity.async_set_preset_mode("boost"),
            entity.async_set_temperature(temperature=21),
        )

        self.assertEqual(len(transport.writes), 1)
        self.assertEqual(
            transport.writes[0][1],
            bytes.fromhex(
                "a02409b0000143b30001156c010101c4010100"
                "6f0101016e0101006d01010080000130d0000141"
            ),
        )
        self.assertEqual(entity.native_target_temperature, 21.0)
        self.assertEqual(entity.preset_mode, "boost")

    async def test_sparse_heat_to_fan_confirmation_keeps_climate_available(self) -> None:
        fan_only = A1.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000145")
        ).replace(bytes.fromhex("c4010100"), bytes.fromhex("c4010101"))
        sparse_fan_only = without_epc(fan_only, 0x8000)
        transport = ControlGatt(
            initial_state=A1, confirmations=(sparse_fan_only, fan_only)
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        await entity.async_set_hvac_mode(HVACMode.FAN_ONLY)

        self.assertTrue(entity.available)
        self.assertEqual(entity.hvac_mode, HVACMode.FAN_ONLY)
        self.assertEqual(coordinator.last_command_confirmation.status, "confirmed")

    async def test_nanoex_switch_toggles_in_confirmed_ordinary_fan_only(self) -> None:
        from custom_components.panasonic_papagz_ble.switch import PAPAGZNanoeSwitch

        ordinary_fan = A1.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000145")
        ).replace(bytes.fromhex("f201022000"), bytes.fromhex("f201020000"))
        ordinary_fan_nanoe_on = ordinary_fan.replace(
            bytes.fromhex("f201020000"), bytes.fromhex("f201022000")
        ).replace(bytes.fromhex("c4010100"), bytes.fromhex("c4010101"))
        transport = ControlGatt(
            initial_state=ordinary_fan,
            confirmations=(ordinary_fan_nanoe_on, ordinary_fan),
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
            beep_on_command=False,
        )
        await coordinator.async_refresh()
        entity = PAPAGZNanoeSwitch(coordinator)

        self.assertFalse(entity.is_on)
        self.assertTrue(entity.available)

        await entity.async_turn_on()
        self.assertTrue(entity.is_on)
        self.assertTrue(entity.available)
        self.assertTrue(coordinator.data.state.power)
        self.assertTrue(coordinator.data.state.alone_nanoe)

        await entity.async_turn_off()
        self.assertFalse(entity.is_on)
        self.assertTrue(entity.available)
        self.assertEqual(
            [write[1].hex() for write in transport.writes],
            [
                "a0110480000130b0000145f201022000c4010100",
                "a0110480000130b0000145f201020000c4010100",
            ],
        )

    async def test_ordinary_heat_preserves_confirmed_aux_heat(self) -> None:
        for confirmed_aux in (False, True):
            aux_raw = bytes((confirmed_aux,)).hex()
            requests = (
                (
                    "mode",
                    lambda entity: entity.async_set_hvac_mode(HVACMode.HEAT),
                    "a01806b300011380000130b0000143"
                    f"6c0101{aux_raw}c4010100d0000141",
                ),
                (
                    "power_on",
                    lambda entity: entity.async_turn_on(),
                    f"a00c03800001306c0101{aux_raw}d0000141",
                ),
            )
            matching = A1.replace(
                bytes.fromhex("6c010101"),
                bytes.fromhex("6c0101") + bytes((confirmed_aux,)),
            )
            changed = A1.replace(
                bytes.fromhex("6c010101"),
                bytes.fromhex("6c0101") + bytes((not confirmed_aux,)),
            )
            for action, request, expected_frame in requests:
                for name, confirmations, unconfirmed in (
                    ("preserved", (matching,), False),
                    ("changed", (changed,), True),
                ):
                    with self.subTest(
                        action=action,
                        confirmed_aux=confirmed_aux,
                        readback=name,
                    ):
                        transport = ControlGatt(
                            initial_state=matching.replace(
                                bytes.fromhex("80000130"),
                                bytes.fromhex("80000131"),
                            ),
                            confirmations=confirmations,
                            realistic_16_prop=not unconfirmed,
                        )
                        coordinator = PAPAGZCoordinator(
                            None,
                            "address-one",
                            client=PapagzClient(
                                address="address-one",
                                ble_device=object(),
                                connector=lambda *_args, **_kwargs: _resolved(
                                    transport
                                ),
                                indication_timeout=0.01,
                            ),
                        )
                        await coordinator.async_refresh()
                        entity = PAPAGZClimate(coordinator)

                        if unconfirmed:
                            with self.assertRaisesRegex(
                                HomeAssistantError, r"none matched: aux_heat"
                            ):
                                await request(entity)
                        else:
                            await request(entity)

                        self.assertEqual(
                            transport.writes[0][1],
                            bytes.fromhex(expected_frame),
                        )
                        self.assertIs(
                            coordinator.data.state.aux_heat, confirmed_aux
                        )
                        self.assertTrue(entity.available)
                        self.assertEqual(
                            entity.hvac_mode,
                            HVACMode.OFF if unconfirmed else HVACMode.HEAT,
                        )

    async def test_heat_to_fan_preserves_nanoex_with_exact_single_frame(self) -> None:
        initial_off = A1.replace(
            bytes.fromhex("f201022000"), bytes.fromhex("f201020000")
        )
        cases = (
            (False, initial_off, A1_ACTIVE_FAN_NANOE_OFF, "0000"),
            (True, A1, A1_ACTIVE_FAN_NANOE_ON, "2000"),
        )
        for beep in (True, False):
            for nanoe, initial, confirmation, nanoe_raw in cases:
                with self.subTest(beep=beep, nanoe=nanoe):
                    transport = ControlGatt(
                        initial_state=initial, confirmations=(confirmation,)
                    )
                    coordinator = PAPAGZCoordinator(
                        None,
                        "address-one",
                        client=PapagzClient(
                            address="address-one",
                            ble_device=object(),
                            connector=lambda *_args, **_kwargs: _resolved(transport),
                            indication_timeout=0.01,
                        ),
                        beep_on_command=beep,
                    )
                    await coordinator.async_refresh()

                    await PAPAGZClimate(coordinator).async_set_hvac_mode(
                        HVACMode.FAN_ONLY
                    )

                    body = bytes.fromhex(
                        f"80000130b0000145f20102{nanoe_raw}c4010100"
                    )
                    expected = (
                        bytes((0xA0, len(body) + 4, 5))
                        + body
                        + bytes.fromhex("d0000141")
                        if beep
                        else bytes((0xA0, len(body), 4)) + body
                    )
                    self.assertEqual(
                        transport.writes,
                        [
                            (
                                "0000b006-0000-1000-8000-00805f9b34fb",
                                expected,
                                True,
                            )
                        ],
                    )
                    self.assertTrue(coordinator.data.state.power)
                    self.assertEqual(coordinator.data.state.mode, HvacMode.FAN_ONLY)
                    self.assertIs(coordinator.data.state.nanoe, nanoe)
                    self.assertIs(coordinator.data.state.alone_nanoe, nanoe)

    async def test_fan_mode_with_nanoex_accepts_firmware_marker(self) -> None:
        expected_frames = {
            True: "a0150580000130b0000145f201022000c4010100d0000141",
            False: "a0110480000130b0000145f201022000c4010100",
        }
        for beep, expected in expected_frames.items():
            with self.subTest(beep=beep):
                transport = ControlGatt(
                    initial_state=A1_ACTIVE_FAN_NANOE_OFF,
                    confirmations=(A1_ACTIVE_FAN_NANOE_ON,),
                )
                coordinator = PAPAGZCoordinator(
                    None,
                    "address-one",
                    client=PapagzClient(
                        address="address-one",
                        ble_device=object(),
                        connector=lambda *_args, **_kwargs: _resolved(transport),
                        indication_timeout=0.01,
                    ),
                    beep_on_command=beep,
                )
                await coordinator.async_refresh()

                await coordinator.async_write_command(
                    CommandIntent(mode=HvacMode.FAN_ONLY, nanoe=True)
                )

                self.assertEqual(
                    transport.writes,
                    [
                        (
                            "0000b006-0000-1000-8000-00805f9b34fb",
                            bytes.fromhex(expected),
                            True,
                        )
                    ],
                )
                self.assertTrue(coordinator.data.state.power)
                self.assertEqual(coordinator.data.state.mode, HvacMode.FAN_ONLY)
                self.assertTrue(coordinator.data.state.nanoe)
                self.assertTrue(coordinator.data.state.alone_nanoe)
                self.assertEqual(
                    coordinator.last_command_confirmation.status,
                    "confirmed",
                )

    async def test_off_to_fan_nanoex_on_accepts_active_marker_confirmation(self) -> None:
        transport = ControlGatt(
            initial_state=A1_OFF, confirmations=(A1_ACTIVE_FAN_NANOE_ON,)
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        await PAPAGZClimate(coordinator).async_set_hvac_mode(HVACMode.FAN_ONLY)

        self.assertEqual(
            transport.writes,
            [
                (
                    "0000b006-0000-1000-8000-00805f9b34fb",
                    bytes.fromhex(
                        "a0150580000130b0000145f201022000c4010100d0000141"
                    ),
                    True,
                )
            ],
        )
        self.assertTrue(coordinator.data.state.power)
        self.assertEqual(coordinator.data.state.mode, HvacMode.FAN_ONLY)
        self.assertTrue(coordinator.data.state.nanoe)
        self.assertTrue(coordinator.data.state.alone_nanoe)

    async def test_active_fan_marker_without_power_is_not_confirmed(self) -> None:
        transport = ControlGatt(
            initial_state=A1, confirmations=(A1_STANDALONE_OFF,)
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        climate = PAPAGZClimate(coordinator)

        with self.assertRaisesRegex(
            HomeAssistantError, r"none matched: power \(expected=True, got=False\)"
        ):
            await climate.async_set_hvac_mode(HVACMode.FAN_ONLY)

        self.assertEqual(len(transport.writes), 1)
        self.assertTrue(coordinator.data.state.power)
        self.assertEqual(coordinator.data.state.mode, HvacMode.HEAT)

    async def test_active_fan_nanoex_off_rejects_standalone_off_tuple(self) -> None:
        from custom_components.panasonic_papagz_ble.switch import PAPAGZNanoeSwitch

        transport = ControlGatt(
            initial_state=A1_ACTIVE_FAN_NANOE_ON,
            confirmations=(A1_STANDALONE_OFF,),
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        with self.assertRaisesRegex(
            HomeAssistantError, r"none matched: power \(expected=True, got=False\)"
        ):
            await PAPAGZNanoeSwitch(coordinator).async_turn_off()

        self.assertEqual(
            transport.writes,
            [
                (
                    "0000b006-0000-1000-8000-00805f9b34fb",
                    bytes.fromhex(
                        "a0150580000130b0000145f201020000c4010100d0000141"
                    ),
                    True,
                )
            ],
        )
        self.assertTrue(coordinator.data.state.power)
        self.assertTrue(coordinator.data.state.nanoe)
        self.assertTrue(coordinator.data.state.alone_nanoe)

    async def test_sleep_waits_for_matching_fan_and_illumination_readback(self) -> None:
        preset_only = A1.replace(
            bytes.fromhex("6d010100"), bytes.fromhex("6d010101")
        )
        transport = ControlGatt(initial_state=A1_OFF, confirmations=(preset_only,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        with self.assertRaisesRegex(
            HomeAssistantError, r"none matched: fan \(expected=quiet, got=auto\)"
        ):
            await entity.async_set_preset_mode("sleep")

        self.assertEqual(entity.preset_mode, "none")
        self.assertEqual(entity.fan_mode, "auto")
        self.assertEqual(len(transport.writes), 1)

    async def test_power_on_writes_beep_enabled_frame_and_commits_matching_confirmation(self) -> None:
        transport = ControlGatt(initial_state=A1_OFF, confirmations=(A1,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        await entity.async_turn_on()

        self.assertEqual(
            transport.writes,
            [("0000b006-0000-1000-8000-00805f9b34fb", bytes.fromhex("a00c03800001306c010101d0000141"), True)],
        )
        self.assertEqual(entity.hvac_mode, HVACMode.HEAT)

    async def test_combined_mode_and_temperature_is_one_beep_enabled_compound_write(self) -> None:
        confirmation = A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000142")).replace(
            bytes.fromhex("b3000113"), bytes.fromhex("b3000115")
        )
        transport = ControlGatt(initial_state=A1_OFF, confirmations=(confirmation,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        await entity.async_set_temperature(temperature=21, hvac_mode=HVACMode.COOL)

        self.assertEqual(
            transport.writes,
            [(
                "0000b006-0000-1000-8000-00805f9b34fb",
                bytes.fromhex("a01405b300011580000130b0000142c4010100d0000141"),
                True,
            )],
        )
        self.assertEqual(entity.hvac_mode, HVACMode.COOL)
        self.assertEqual(entity.native_target_temperature, 21.0)

    async def test_entries_apply_independent_live_options_without_connecting_on_edit(self) -> None:
        first_b1 = b1_for("AAAAAAAAAAAA_0900_CS-Y18KT10N")
        second_b1 = b1_for("BBBBBBBBBBBB_0900_CS-Y18KT10N")
        first_initial = DiscoveryGatt((first_b1, A1_OFF))
        first_beep = ControlGatt(initial_state=A1_OFF, confirmations=(A1,), b1=first_b1)
        first_silent = ControlGatt(
            initial_state=A1, confirmations=(A1_OFF,), b1=first_b1
        )
        second_initial = DiscoveryGatt((second_b1, A1_OFF))
        second_silent = ControlGatt(
            initial_state=A1_OFF, confirmations=(A1,), b1=second_b1
        )
        first_transports = iter((first_initial, first_beep, first_silent))
        second_transports = iter((second_initial, second_silent))
        connector_calls = 0

        def client_factory(*, address, **kwargs):
            nonlocal connector_calls

            async def connector(*_args, **_kwargs):
                nonlocal connector_calls
                connector_calls += 1
                transports = first_transports if address == "address-one" else second_transports
                return next(transports)

            kwargs["session_linger_seconds"] = 0.0
            kwargs["disconnect_cooldown"] = 0.0
            return PapagzClient(
                address=address,
                ble_device=object(),
                connector=connector,
                indication_timeout=0.01,
                **kwargs,
            )

        class FakeConfigEntries:
            async def async_forward_entry_setups(self, _entry, _platforms) -> None:
                pass

        first_entry = SimpleNamespace(
            entry_id="entry-one",
            unique_id="AAAAAAAAAAAA_0900_CS-Y18KT10N",
            data={"address": "address-one"},
            options={"beep_on_command": True},
        )
        second_entry = SimpleNamespace(
            entry_id="entry-two",
            unique_id="BBBBBBBBBBBB_0900_CS-Y18KT10N",
            data={"address": "address-two"},
            options={"beep_on_command": False},
        )
        hass = SimpleNamespace(data={}, config_entries=FakeConfigEntries())

        with patch(
            "custom_components.panasonic_papagz_ble.coordinator.PapagzClient",
            side_effect=client_factory,
        ):
            await async_setup_entry(hass, first_entry)
            await async_setup_entry(hass, second_entry)

            first = PAPAGZClimate(hass.data["panasonic_papagz_ble"]["entry-one"])
            second = PAPAGZClimate(hass.data["panasonic_papagz_ble"]["entry-two"])
            await first.async_turn_on()
            await second.async_turn_on()

            self.assertEqual(
                first_beep.writes[0][1],
                bytes.fromhex("a00c03800001306c010101d0000141"),
            )
            self.assertEqual(
                second_silent.writes[0][1],
                bytes.fromhex("a00802800001306c010101"),
            )

            calls_before_edit = connector_calls
            options_flow = PAPAGZConfigFlow.async_get_options_flow(first_entry)
            options_flow._config_entry = first_entry
            options_result = await options_flow.async_step_init(
                {"beep_on_command": False, "protocol_diagnostics": True}
            )
            first_entry.options = options_result["data"]

            self.assertEqual(connector_calls, calls_before_edit)
            self.assertEqual(len(first_silent.writes), 0)

            await first.async_turn_off()

        self.assertEqual(calls_before_edit, 4)
        self.assertEqual(connector_calls, 5)
        self.assertEqual(
            first_silent.writes[0][1],
            bytes.fromhex("a0040180000131"),
        )

    async def test_beep_disabled_writes_complete_silent_compound_frame(self) -> None:
        confirmation = A1.replace(bytes.fromhex("b3000113"), bytes.fromhex("b3000115"))
        confirmation = confirmation.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000142")
        )
        transport = ControlGatt(initial_state=A1_OFF, confirmations=(confirmation,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
            beep_on_command=False,
        )
        await coordinator.async_refresh()

        await PAPAGZClimate(coordinator).async_set_temperature(
            temperature=21, hvac_mode=HVACMode.COOL
        )

        self.assertEqual(
            transport.writes,
            [(
                "0000b006-0000-1000-8000-00805f9b34fb",
                bytes.fromhex("a01004b300011580000130b0000142c4010100"),
                True,
            )],
        )

    async def test_temperature_only_turns_off_unit_on_with_one_beep_enabled_frame(self) -> None:
        confirmation = A1.replace(bytes.fromhex("b3000113"), bytes.fromhex("b3000117"))
        transport = ControlGatt(initial_state=A1_OFF, confirmations=(confirmation,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        await entity.async_set_temperature(temperature=23)

        self.assertEqual(
            transport.writes,
            [(
                "0000b006-0000-1000-8000-00805f9b34fb",
                bytes.fromhex("a01004b3000117800001306c010101d0000141"),
                True,
            )],
        )
        self.assertTrue(coordinator.data.state.power)
        self.assertEqual(entity.native_target_temperature, 23.0)

    async def test_fan_only_rejects_temperature_without_writing(self) -> None:
        fan_only = A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000145"))
        transport = ControlGatt(initial_state=fan_only, confirmations=())
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        with self.assertRaisesRegex(ServiceValidationError, "fan-only"):
            await entity.async_set_temperature(temperature=21)
        with self.assertRaisesRegex(ServiceValidationError, "fan-only"):
            await entity.async_set_temperature(
                temperature=21, hvac_mode=HVACMode.FAN_ONLY
            )

        self.assertEqual(transport.writes, [])

    async def test_invalid_temperatures_are_service_errors_before_any_write(self) -> None:
        transport = ControlGatt(initial_state=A1, confirmations=())
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        for target, message in ((20.5, "whole degree"), (15, "16..30"), (31, "16..30")):
            with self.subTest(target=target):
                with self.assertRaisesRegex(ServiceValidationError, message):
                    await entity.async_set_temperature(temperature=target)

        self.assertEqual(transport.writes, [])

    async def test_service_waits_through_mismatched_a1_until_matching_confirmation(self) -> None:
        transport = ControlGatt(initial_state=A1_OFF, confirmations=(A1_OFF, A1))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        await entity.async_turn_on()

        self.assertTrue(coordinator.data.state.power)
        self.assertEqual(len(transport.writes), 1)

    async def test_closely_sequential_intents_coalesce_to_one_final_patch(self) -> None:
        confirmation = A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000142")).replace(
            bytes.fromhex("b3000113"), bytes.fromhex("b3000115")
        )
        transport = ControlGatt(initial_state=A1, confirmations=(confirmation,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        await asyncio.gather(
            entity.async_set_hvac_mode(HVACMode.COOL),
            entity.async_set_temperature(temperature=21),
        )

        self.assertEqual(len(transport.writes), 1)
        self.assertEqual(
            transport.writes[0][1],
            bytes.fromhex("a01405b300011580000130b0000142c4010100d0000141"),
        )
        self.assertEqual(entity.hvac_mode, HVACMode.COOL)
        self.assertEqual(entity.native_target_temperature, 21.0)

    async def test_mode_fan_and_vane_share_one_complete_coalesced_write(self) -> None:
        confirmation = A1.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000142")
        )
        confirmation = confirmation.replace(
            bytes.fromhex("a0000141"), bytes.fromhex("a0000132")
        )
        confirmation = confirmation.replace(
            bytes.fromhex("f4010141"), bytes.fromhex("f4010142")
        )
        transport = ControlGatt(initial_state=A1, confirmations=(confirmation,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
            command_coalesce_delay=0.01,
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        await asyncio.gather(
            entity.async_set_hvac_mode(HVACMode.COOL),
            entity.async_set_fan_mode("low"),
            entity.async_set_swing_mode("pos_5"),
        )

        self.assertEqual(
            transport.writes,
            [(
                "0000b006-0000-1000-8000-00805f9b34fb",
                bytes.fromhex(
                    "a01c07b3000113a0000132f401014280000130b0000142c4010100d0000141"
                ),
                True,
            )],
        )
        self.assertEqual(entity.hvac_mode, HVACMode.COOL)
        self.assertEqual(entity.fan_mode, "low")
        self.assertEqual(entity.swing_mode, "pos_5")

    async def test_cool_then_temperature_coalesces_from_confirmed_fan_only(self) -> None:
        fan_only = A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000145"))
        confirmation = A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000142")).replace(
            bytes.fromhex("b3000113"), bytes.fromhex("b3000115")
        )
        transport = ControlGatt(initial_state=fan_only, confirmations=(confirmation,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
            command_coalesce_delay=0.02,
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        mode_call = asyncio.create_task(entity.async_set_hvac_mode(HVACMode.COOL))
        await asyncio.sleep(0)
        temperature_call = asyncio.create_task(entity.async_set_temperature(temperature=21))
        await asyncio.gather(mode_call, temperature_call)

        self.assertEqual(len(transport.writes), 1)
        self.assertEqual(entity.hvac_mode, HVACMode.COOL)
        self.assertEqual(entity.native_target_temperature, 21.0)

    async def test_queued_command_is_encoded_from_the_poll_fresh_state(self) -> None:
        fan_only = A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000145"))
        transports = iter((
            DiscoveryGatt((B1, A1)),
            BlockingPollGatt(initial_state=fan_only),
            ControlGatt(initial_state=fan_only, confirmations=(fan_only,)),
        ))
        blocking_poll = None

        async def connector(*_args, **_kwargs):
            nonlocal blocking_poll
            transport = next(transports)
            if isinstance(transport, BlockingPollGatt):
                blocking_poll = transport
            return transport

        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=connector,
                indication_timeout=0.01,
            ),
            command_coalesce_delay=0.01,
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)
        poll = asyncio.create_task(coordinator.async_refresh())
        await asyncio.sleep(0)
        assert blocking_poll is not None
        await blocking_poll.read_started.wait()
        command = asyncio.create_task(entity.async_set_temperature(temperature=21))
        await asyncio.sleep(0.02)
        blocking_poll.release.set()
        await poll

        with self.assertRaisesRegex(ServiceValidationError, "fan-only"):
            await command

    async def test_active_poll_precedes_queued_command_while_other_unit_remains_independent(self) -> None:
        first_initial = DiscoveryGatt((B1, A1_OFF))
        blocking_poll = BlockingPollGatt(initial_state=A1_OFF)
        first_command = ControlGatt(initial_state=A1_OFF, confirmations=(A1,))
        first_transports = iter((first_initial, blocking_poll, first_command))

        second_initial = DiscoveryGatt((B1, A1_OFF))
        second_command = ControlGatt(initial_state=A1_OFF, confirmations=(A1,))
        second_transports = iter((second_initial, second_command))

        async def first_connector(*_args, **_kwargs):
            return next(first_transports)

        async def second_connector(*_args, **_kwargs):
            return next(second_transports)

        first = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=first_connector,
                indication_timeout=0.01,
            ),
            command_coalesce_delay=0.01,
        )
        second = PAPAGZCoordinator(
            None,
            "address-two",
            client=PapagzClient(
                address="address-two",
                ble_device=object(),
                connector=second_connector,
                indication_timeout=0.01,
            ),
            command_coalesce_delay=0.01,
        )
        await first.async_refresh()
        await second.async_refresh()

        poll = asyncio.create_task(first.async_refresh())
        await blocking_poll.read_started.wait()
        first_write = asyncio.create_task(PAPAGZClimate(first).async_turn_on())
        await asyncio.sleep(0.03)
        self.assertEqual(first_command.writes, [])

        await PAPAGZClimate(second).async_turn_on()
        self.assertEqual(len(second_command.writes), 1)
        self.assertTrue(second.data.state.power)

        blocking_poll.release.set()
        await poll
        await first_write
        self.assertEqual(len(first_command.writes), 1)
        self.assertTrue(first.data.state.power)

    async def test_poll_identity_mismatch_marks_unavailable_immediately(self) -> None:
        transports = iter(
            (
                DiscoveryGatt((B1, A1)),
                DiscoveryGatt(
                    (b1_for("AAAAAAAAAAAA_0900_CS-Y18KT10N"), A1)
                ),
            )
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            expected_identity=Identity(
                dev_id="B812DAFA44CC_0900_CS-Y18KT10N",
                mac="B8:12:DA:FA:44:CC",
                category="0900",
                model="CS-Y18KT10N",
            ),
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(next(transports)),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        with self.assertRaisesRegex(RuntimeError, "different PAPAGZ DevID") as raised:
            await coordinator.async_refresh()

        self.assertNotIn("PAPAGZ GATT transaction failed", str(raised.exception))
        self.assertFalse(coordinator.available)

    async def test_poll_fractional_temperature_step_marks_unavailable_immediately(self) -> None:
        class FractionalCapabilityGatt(DiscoveryGatt):
            async def read_gatt_char(self, uuid: str) -> bytes:
                await super().read_gatt_char(uuid)
                return b"4,83,228,46,0,0"

        transports = iter(
            (
                DiscoveryGatt((B1, A1)),
                FractionalCapabilityGatt((B1, A1)),
            )
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(next(transports)),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        with self.assertRaisesRegex(
            RuntimeError, "unsupported fractional temperature step"
        ) as raised:
            await coordinator.async_refresh()

        self.assertNotIn("PAPAGZ GATT transaction failed", str(raised.exception))
        self.assertFalse(coordinator.available)

    async def test_poll_failures_retain_state_then_unavailable_after_three_and_recover(self) -> None:
        transports = iter((
            DiscoveryGatt((B1, A1)),
            OSError("first radio outage"),
            OSError("second radio outage"),
            OSError("third radio outage"),
            DiscoveryGatt((B1, A1)),
        ))

        async def connector(*_args, **_kwargs):
            outcome = next(transports)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=connector,
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)
        original_state = coordinator.data.state

        for failure_number in range(1, 4):
            with self.subTest(failure_number=failure_number):
                with self.assertRaises(RuntimeError):
                    await coordinator.async_refresh()
                self.assertIs(coordinator.data.state, original_state)
                self.assertEqual(entity.available, failure_number < 3)

        with self.assertLogs(
            "custom_components.panasonic_papagz_ble.coordinator", level="INFO"
        ) as logs:
            await coordinator.async_refresh()

        self.assertTrue(entity.available)
        self.assertTrue(any("successful recovery" in message for message in logs.output))

    async def test_poll_schedule_follows_confirmed_power_and_command_readback_resets_it(self) -> None:
        initial = DiscoveryGatt((B1, A1))
        confirmation = ControlGatt(initial_state=A1, confirmations=(A1_OFF,))
        connector_calls = 0

        async def connector(*_args, **_kwargs):
            nonlocal connector_calls
            connector_calls += 1
            return initial if connector_calls == 1 else confirmation

        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=connector,
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        self.assertEqual(coordinator.update_interval, timedelta(seconds=60))

        await PAPAGZClimate(coordinator).async_turn_off()

        self.assertEqual(coordinator.update_interval, timedelta(seconds=300))

    async def test_later_matching_poll_reconciles_an_unconfirmed_write_without_replay(self) -> None:
        initial = DiscoveryGatt((B1, A1_OFF))
        unconfirmed = ControlGatt(initial_state=A1_OFF, confirmations=(A1_OFF,))
        reconciled = DiscoveryGatt((B1, A1))
        transports = iter((initial, unconfirmed, reconciled))

        async def connector(*_args, **_kwargs):
            return next(transports)

        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=connector,
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        with self.assertRaises(HomeAssistantError):
            await entity.async_turn_on()
        self.assertFalse(coordinator.data.state.power)
        self.assertEqual(len(unconfirmed.writes), 1)

        with self.assertLogs(
            "custom_components.panasonic_papagz_ble.coordinator", level="INFO"
        ) as logs:
            await coordinator.async_refresh()

        self.assertTrue(coordinator.data.state.power)
        self.assertEqual(len(unconfirmed.writes), 1)
        self.assertTrue(any("reconciled" in message for message in logs.output))

    async def test_unrelated_poll_expires_pending_unconfirmed_expectation(self) -> None:
        transports = iter(
            (
                DiscoveryGatt((B1, A1_OFF)),
                ControlGatt(initial_state=A1_OFF, confirmations=(A1_OFF,)),
                DiscoveryGatt((B1, A1_OFF)),
                DiscoveryGatt((B1, A1)),
            )
        )
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(next(transports)),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        with self.assertRaises(HomeAssistantError):
            await PAPAGZClimate(coordinator).async_turn_on()
        self.assertIs(
            coordinator.last_command_confirmation.status,
            CommandConfirmationStatus.UNCONFIRMED,
        )

        await coordinator.async_refresh()
        await coordinator.async_refresh()

        self.assertIs(
            coordinator.last_command_confirmation.status,
            CommandConfirmationStatus.UNCONFIRMED,
        )

    async def test_unconfirmed_write_keeps_old_state_logs_and_is_not_replayed(self) -> None:
        transport = ControlGatt(initial_state=A1_OFF, confirmations=(A1_OFF,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        with self.assertLogs("custom_components.panasonic_papagz_ble.client", level="WARNING") as logs:
            with self.assertRaisesRegex(
                HomeAssistantError, r"none matched: power \(expected=True, got=False\)"
            ):
                await entity.async_turn_on()

        self.assertFalse(coordinator.data.state.power)
        self.assertEqual(len(transport.writes), 1)
        self.assertTrue(any("unconfirmed" in message for message in logs.output))

    async def test_repeated_unconfirmed_writes_do_not_mark_radio_unavailable(self) -> None:
        transport = ControlGatt(initial_state=A1_OFF, confirmations=(A1_OFF,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        for _attempt in range(3):
            with self.assertRaisesRegex(
                HomeAssistantError, r"none matched: power \(expected=True, got=False\)"
            ):
                await entity.async_turn_on()

        self.assertFalse(coordinator.data.state.power)
        self.assertTrue(coordinator.available)
        self.assertEqual(len(transport.writes), 3)

    async def test_three_setup_or_write_failures_mark_coordinator_unavailable(self) -> None:
        for failure_path in ("setup", "write"):
            with self.subTest(failure_path=failure_path):
                if failure_path == "setup":
                    transport = ControlGatt(
                        initial_state=A1_OFF, confirmations=(A1,)
                    )
                    connector_calls = 0

                    async def connector(*_args, **_kwargs):
                        nonlocal connector_calls
                        connector_calls += 1
                        if connector_calls == 1:
                            return transport
                        raise OSError("setup transport unavailable")

                    client = PapagzClient(
                        address="address-one",
                        ble_device=object(),
                        connector=connector,
                        indication_timeout=0.01,
                        command_setup_attempts=1,
                    )
                else:
                    transport = ControlGatt(
                        initial_state=A1_OFF,
                        confirmations=(),
                        write_error=OSError("write transport failed"),
                    )
                    client = PapagzClient(
                        address="address-one",
                        ble_device=object(),
                        connector=lambda *_args, **_kwargs: _resolved(transport),
                        indication_timeout=0.01,
                    )

                coordinator = PAPAGZCoordinator(
                    None, "address-one", client=client
                )
                await coordinator.async_refresh()
                entity = PAPAGZClimate(coordinator)

                for failure_number in range(1, 4):
                    with self.assertRaises(HomeAssistantError):
                        await entity.async_turn_on()
                    self.assertEqual(
                        coordinator.available,
                        failure_number < 3,
                        "only the third transport failure may make entities unavailable",
                    )

                self.assertFalse(coordinator.available)
                self.assertTrue(coordinator.data.state.power is False)

    async def test_connection_and_write_failures_are_immediate_service_errors(self) -> None:
        transport = ControlGatt(initial_state=A1_OFF, confirmations=(A1,))
        connector_calls = 0

        async def connector(*_args, **_kwargs):
            nonlocal connector_calls
            connector_calls += 1
            if connector_calls == 1:
                return transport
            raise OSError("radio unavailable")

        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=connector,
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        with self.assertRaisesRegex(HomeAssistantError, "radio unavailable"):
            await PAPAGZClimate(coordinator).async_turn_on()
        self.assertFalse(coordinator.data.state.power)
        self.assertEqual(transport.writes, [])

        write_transport = ControlGatt(
            initial_state=A1_OFF,
            confirmations=(),
            write_error=OSError("GATT write failed"),
        )
        write_coordinator = PAPAGZCoordinator(
            None,
            "address-two",
            client=PapagzClient(
                address="address-two",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(write_transport),
                indication_timeout=0.01,
            ),
        )
        await write_coordinator.async_refresh()

        with self.assertRaisesRegex(HomeAssistantError, "GATT write failed"):
            await PAPAGZClimate(write_coordinator).async_turn_on()
        self.assertFalse(write_coordinator.data.state.power)
        self.assertEqual(len(write_transport.writes), 1)

    async def test_every_hvac_mode_and_off_has_a_complete_golden_write(self) -> None:
        cases = (
            (HVACMode.AUTO, 0x41, "a01405b300011380000130b0000141c4010100d0000141"),
            (HVACMode.COOL, 0x42, "a01405b300011380000130b0000142c4010100d0000141"),
            (
                HVACMode.HEAT,
                0x43,
                "a01806b300011380000130b00001436c010101c4010100d0000141",
            ),
            (HVACMode.DRY, 0x44, "a01405b300011380000130b0000144c4010100d0000141"),
            (
                HVACMode.FAN_ONLY,
                0x45,
                "a0150580000130b0000145f201022000c4010100d0000141",
            ),
            (HVACMode.OFF, None, "a0080280000131d0000141"),
        )
        for requested, mode_raw, expected in cases:
            with self.subTest(requested=requested):
                if mode_raw is None:
                    confirmation = A1_OFF
                else:
                    confirmation = A1.replace(
                        bytes.fromhex("b0000143"), bytes((0xB0, 0, 1, mode_raw))
                    )
                    if requested == HVACMode.FAN_ONLY:
                        confirmation = confirmation.replace(
                            bytes.fromhex("c4010100"), bytes.fromhex("c4010101")
                        )
                transport = ControlGatt(initial_state=A1, confirmations=(confirmation,))
                coordinator = PAPAGZCoordinator(
                    None,
                    "address-one",
                    client=PapagzClient(
                        address="address-one",
                        ble_device=object(),
                        connector=lambda *_args, **_kwargs: _resolved(transport),
                        indication_timeout=0.01,
                    ),
                )
                await coordinator.async_refresh()

                await PAPAGZClimate(coordinator).async_set_hvac_mode(requested)

                self.assertEqual(
                    transport.writes[0][1],
                    bytes.fromhex(expected),
                )

    async def test_mode_only_writes_power_on_and_selected_mode(self) -> None:
        confirmation = A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000144"))
        transport = ControlGatt(initial_state=A1_OFF, confirmations=(confirmation,))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        await entity.async_set_hvac_mode(HVACMode.DRY)

        self.assertEqual(
            transport.writes,
            [(
                "0000b006-0000-1000-8000-00805f9b34fb",
                bytes.fromhex("a01405b300011380000130b0000144c4010100d0000141"),
                True,
            )],
        )
        self.assertEqual(entity.hvac_mode, HVACMode.DRY)

    async def test_rescan_button_replaces_route_without_writing_and_recovers_entity(self) -> None:
        outcomes = iter((
            DiscoveryGatt((B1, A1)),
            OSError("first failure"),
            OSError("second failure"),
            OSError("third failure"),
        ))

        async def old_connector(*_args, **_kwargs):
            outcome = next(outcomes)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        candidate = ReadOnlyRescanGatt((B1, A1))
        old_client = PapagzClient(
            address="old-route",
            ble_device=object(),
            connector=old_connector,
            indication_timeout=0.01,
        )
        entry = SimpleNamespace(
            entry_id="entry-one",
            unique_id="B812DAFA44CC_0900_CS-Y18KT10N",
            data={"address": "old-route"},
        )

        class FakeConfigEntries:
            def __init__(self) -> None:
                self.updates = []

            def async_update_entry(self, updated_entry, **kwargs) -> None:
                self.updates.append((updated_entry, kwargs))
                updated_entry.data = kwargs["data"]

        config_entries = FakeConfigEntries()

        async def discovery_factory():
            yield SimpleNamespace(
                address="new-route",
                name="PAPAGZ#",
                device=object(),
                connectable=True,
            )

        coordinator = PAPAGZCoordinator(
            SimpleNamespace(config_entries=config_entries),
            "old-route",
            client=old_client,
            expected_identity=Identity(
                dev_id="B812DAFA44CC_0900_CS-Y18KT10N",
                mac="B8:12:DA:FA:44:CC",
                category="0900",
                model="CS-Y18KT10N",
            ),
            config_entry=entry,
            discovery_factory=discovery_factory,
            client_factory=lambda **kwargs: PapagzClient(
                **kwargs,
                connector=lambda *_args, **_kwargs: _resolved(candidate),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)
        for _ in range(3):
            with self.assertRaises(RuntimeError):
                await coordinator.async_refresh()
        self.assertFalse(entity.available)

        await PAPAGZRescanButton(coordinator).async_press()

        self.assertTrue(entity.available)
        self.assertEqual(coordinator.address, "new-route")
        self.assertEqual(entry.data["address"], "new-route")
        self.assertEqual(len(config_entries.updates), 1)
        self.assertEqual(candidate.writes, [])
        self.assertTrue(candidate.disconnected)
        self.assertEqual(entity.unique_id, "B812DAFA44CC_0900_CS-Y18KT10N")

    async def test_rescan_does_not_pin_stale_ble_device_onto_client(self) -> None:
        discovered_device = object()
        fresh_device = object()
        seen_devices: list[object] = []
        resolved_calls: list[str] = []

        def resolve_device(address: str) -> object:
            resolved_calls.append(address)
            return fresh_device

        transports = iter(
            (
                ReadOnlyRescanGatt((B1, A1)),
                DiscoveryGatt((B1, A1)),
            )
        )

        def candidate_connector(ble_device, _timeout):
            seen_devices.append(ble_device)
            return _resolved(next(transports))

        old_client = PapagzClient(
            address="old-route",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(DiscoveryGatt((B1, A1))),
            indication_timeout=0.01,
        )
        entry = SimpleNamespace(
            entry_id="entry-one",
            unique_id="B812DAFA44CC_0900_CS-Y18KT10N",
            data={"address": "old-route"},
        )

        class FakeConfigEntries:
            def async_update_entry(self, updated_entry, **kwargs) -> None:
                updated_entry.data = kwargs["data"]

        async def discovery_factory():
            yield SimpleNamespace(
                address="new-route",
                name="PAPAGZ#",
                device=discovered_device,
                connectable=True,
            )

        coordinator = PAPAGZCoordinator(
            SimpleNamespace(config_entries=FakeConfigEntries()),
            "old-route",
            client=old_client,
            expected_identity=Identity(
                dev_id="B812DAFA44CC_0900_CS-Y18KT10N",
                mac="B8:12:DA:FA:44:CC",
                category="0900",
                model="CS-Y18KT10N",
            ),
            config_entry=entry,
            discovery_factory=discovery_factory,
            client_factory=lambda **kwargs: PapagzClient(
                **kwargs,
                ble_device_resolver=resolve_device,
                connector=candidate_connector,
                indication_timeout=0.01,
            ),
        )

        await PAPAGZRescanButton(coordinator).async_press()
        self.assertEqual(seen_devices, [discovered_device])
        self.assertEqual(resolved_calls, [])

        await coordinator.async_refresh()
        self.assertEqual(resolved_calls, ["new-route"])
        self.assertEqual(seen_devices, [discovered_device, fresh_device])

    async def test_rescan_button_rejects_mismatched_dev_id_without_changing_route_or_state(self) -> None:
        original = DiscoveryGatt((B1, A1))
        old_client = PapagzClient(
            address="old-route",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(original),
            indication_timeout=0.01,
        )
        mismatched = ReadOnlyRescanGatt(
            (b1_for("AAAAAAAAAAAA_0900_CS-Y18KT10N"), A1)
        )
        entry = SimpleNamespace(
            entry_id="entry-one",
            unique_id="B812DAFA44CC_0900_CS-Y18KT10N",
            data={"address": "old-route"},
        )

        class FakeConfigEntries:
            def async_update_entry(self, *_args, **_kwargs) -> None:
                self.fail("a mismatched identity must not update the entry")

            def fail(self, message):
                raise AssertionError(message)

        async def discovery_factory():
            yield SimpleNamespace(
                address="wrong-route",
                name="PAPAGZ-CS",
                device=object(),
                connectable=True,
            )

        coordinator = PAPAGZCoordinator(
            SimpleNamespace(config_entries=FakeConfigEntries()),
            "old-route",
            client=old_client,
            expected_identity=Identity(
                dev_id="B812DAFA44CC_0900_CS-Y18KT10N",
                mac="B8:12:DA:FA:44:CC",
                category="0900",
                model="CS-Y18KT10N",
            ),
            config_entry=entry,
            discovery_factory=discovery_factory,
            client_factory=lambda **kwargs: PapagzClient(
                **kwargs,
                connector=lambda *_args, **_kwargs: _resolved(mismatched),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        confirmed_snapshot = coordinator.data

        with self.assertRaisesRegex(HomeAssistantError, "different PAPAGZ DevID"):
            await PAPAGZRescanButton(coordinator).async_press()

        self.assertIs(coordinator.data, confirmed_snapshot)
        self.assertIs(coordinator.client, old_client)
        self.assertEqual(coordinator.address, "old-route")
        self.assertEqual(entry.data["address"], "old-route")
        self.assertEqual(mismatched.writes, [])

    async def test_rescan_button_requires_b1_and_a1_before_committing_and_keeps_state(self) -> None:
        original = DiscoveryGatt((B1, A1))
        old_client = PapagzClient(
            address="old-route",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(original),
            indication_timeout=0.01,
        )
        incomplete = ReadOnlyRescanGatt((B1,))
        entry = SimpleNamespace(
            entry_id="entry-one",
            unique_id="B812DAFA44CC_0900_CS-Y18KT10N",
            data={"address": "old-route"},
        )

        class FakeConfigEntries:
            def async_update_entry(self, *_args, **_kwargs) -> None:
                raise AssertionError("incomplete snapshots must not update the entry")

        async def discovery_factory():
            yield SimpleNamespace(
                address="incomplete-route",
                name="PAPAGZ#",
                device=object(),
                connectable=True,
            )

        coordinator = PAPAGZCoordinator(
            SimpleNamespace(config_entries=FakeConfigEntries()),
            "old-route",
            client=old_client,
            expected_identity=Identity(
                dev_id="B812DAFA44CC_0900_CS-Y18KT10N",
                mac="B8:12:DA:FA:44:CC",
                category="0900",
                model="CS-Y18KT10N",
            ),
            config_entry=entry,
            discovery_factory=discovery_factory,
            client_factory=lambda **kwargs: PapagzClient(
                **kwargs,
                connector=lambda *_args, **_kwargs: _resolved(incomplete),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        confirmed_snapshot = coordinator.data

        with self.assertRaisesRegex(HomeAssistantError, "complete B1.*A1"):
            await PAPAGZRescanButton(coordinator).async_press()

        self.assertIs(coordinator.data, confirmed_snapshot)
        self.assertEqual(coordinator.address, "old-route")
        self.assertEqual(incomplete.writes, [])

    async def test_concurrent_rescan_buttons_share_one_active_discovery_transaction(self) -> None:
        original = DiscoveryGatt((B1, A1))
        candidate = ReadOnlyRescanGatt((B1, A1))
        old_client = PapagzClient(
            address="old-route",
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(original),
            indication_timeout=0.01,
        )
        entry = SimpleNamespace(
            entry_id="entry-one",
            unique_id="B812DAFA44CC_0900_CS-Y18KT10N",
            data={"address": "old-route"},
        )
        discovery_started = asyncio.Event()
        release_discovery = asyncio.Event()
        discovery_calls = 0
        candidate_calls = 0

        class FakeConfigEntries:
            def __init__(self) -> None:
                self.updates = 0

            def async_update_entry(self, updated_entry, *, data) -> None:
                self.updates += 1
                updated_entry.data = data

        config_entries = FakeConfigEntries()

        async def discovery_factory():
            nonlocal discovery_calls
            discovery_calls += 1
            discovery_started.set()
            await release_discovery.wait()
            yield SimpleNamespace(
                address="new-route",
                name="PAPAGZ#",
                device=object(),
                connectable=True,
            )

        def client_factory(**kwargs):
            nonlocal candidate_calls
            candidate_calls += 1
            return PapagzClient(
                **kwargs,
                connector=lambda *_args, **_kwargs: _resolved(candidate),
                indication_timeout=0.01,
            )

        coordinator = PAPAGZCoordinator(
            SimpleNamespace(config_entries=config_entries),
            "old-route",
            client=old_client,
            expected_identity=Identity(
                dev_id="B812DAFA44CC_0900_CS-Y18KT10N",
                mac="B8:12:DA:FA:44:CC",
                category="0900",
                model="CS-Y18KT10N",
            ),
            config_entry=entry,
            discovery_factory=discovery_factory,
            client_factory=client_factory,
        )
        await coordinator.async_refresh()
        button = PAPAGZRescanButton(coordinator)

        first = asyncio.create_task(button.async_press())
        second = asyncio.create_task(button.async_press())
        await discovery_started.wait()
        release_discovery.set()
        await asyncio.gather(first, second)

        self.assertEqual(discovery_calls, 1)
        self.assertEqual(candidate_calls, 1)
        self.assertEqual(config_entries.updates, 1)
        self.assertEqual(candidate.writes, [])

    async def test_rescan_waits_for_another_entry_using_the_same_advertised_route(self) -> None:
        old_transport = DiscoveryGatt((B1, A1))
        blocking_poll = BlockingPollGatt(initial_state=A1)
        candidate_transport = ReadOnlyRescanGatt((B1, A1))
        candidate_connected = asyncio.Event()

        class FakeConfigEntries:
            def async_update_entry(self, entry, *, data) -> None:
                entry.data = data

        hass = SimpleNamespace(data={}, config_entries=FakeConfigEntries())
        old_client = PapagzClient(
            address="old-route",
            hass=hass,
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(old_transport),
            indication_timeout=0.01,
        )
        route_client = PapagzClient(
            address="shared-route",
            hass=hass,
            ble_device=object(),
            connector=lambda *_args, **_kwargs: _resolved(blocking_poll),
            indication_timeout=0.01,
        )
        route_owner = PAPAGZCoordinator(hass, "shared-route", client=route_client)
        entry = SimpleNamespace(
            entry_id="entry-one",
            unique_id="B812DAFA44CC_0900_CS-Y18KT10N",
            data={"address": "old-route"},
        )

        async def discovery_factory():
            yield SimpleNamespace(
                address="shared-route",
                name="PAPAGZ#",
                device=object(),
                connectable=True,
            )

        def client_factory(**kwargs):
            async def connector(*_args, **_kwargs):
                candidate_connected.set()
                return candidate_transport

            return PapagzClient(
                **kwargs,
                connector=connector,
                indication_timeout=0.01,
            )

        rescanning = PAPAGZCoordinator(
            hass,
            "old-route",
            client=old_client,
            expected_identity=Identity(
                dev_id="B812DAFA44CC_0900_CS-Y18KT10N",
                mac="B8:12:DA:FA:44:CC",
                category="0900",
                model="CS-Y18KT10N",
            ),
            config_entry=entry,
            discovery_factory=discovery_factory,
            client_factory=client_factory,
        )
        await rescanning.async_refresh()

        active_poll = asyncio.create_task(route_owner.async_refresh())
        await blocking_poll.read_started.wait()
        rescan = asyncio.create_task(PAPAGZRescanButton(rescanning).async_press())
        await asyncio.sleep(0.02)
        self.assertFalse(candidate_connected.is_set())

        blocking_poll.release.set()
        await active_poll
        await rescan

        self.assertTrue(candidate_connected.is_set())
        self.assertEqual(candidate_transport.writes, [])

    async def test_production_discovery_observes_only_fresh_connectable_papagz_callbacks(self) -> None:
        registrations = []

        class BluetoothScanningMode:
            ACTIVE = "active"

        bluetooth = ModuleType("homeassistant.components.bluetooth")
        bluetooth.BluetoothScanningMode = BluetoothScanningMode

        def async_register_callback(hass, callback, matcher, mode):
            registration = {
                "callback": callback,
                "matcher": matcher,
                "mode": mode,
                "unregistered": False,
            }
            registrations.append(registration)

            def unregister() -> None:
                registration["unregistered"] = True

            return unregister

        bluetooth.async_register_callback = async_register_callback
        with patch.dict(sys.modules, {"homeassistant.components.bluetooth": bluetooth}):
            discovery = async_discover_papagz(SimpleNamespace(), timeout=0.05)
            result_task = asyncio.create_task(anext(discovery))
            await asyncio.sleep(0)
            registration = registrations[0]
            registration["callback"](
                SimpleNamespace(
                    address="ignored-non-papagz",
                    name="Not PAPAGZ",
                    device=object(),
                    connectable=True,
                ),
                object(),
            )
            registration["callback"](
                SimpleNamespace(
                    address="ignored-passive",
                    name="PAPAGZ#",
                    device=object(),
                    connectable=False,
                ),
                object(),
            )
            device = SimpleNamespace(name="PAPAGZ-CS")
            registration["callback"](
                SimpleNamespace(
                    address="fresh-route",
                    name="PAPAGZ-CS",
                    device=device,
                    connectable=True,
                ),
                object(),
            )
            advertisement = await result_task
            await discovery.aclose()

        self.assertEqual(advertisement.address, "fresh-route")
        self.assertIs(advertisement.device, device)
        self.assertEqual(registration["matcher"], {"connectable": True})
        self.assertEqual(registration["mode"], BluetoothScanningMode.ACTIVE)
        self.assertTrue(registration["unregistered"])

    async def test_discovery_drains_queued_advertisements_after_deadline_expires(self) -> None:
        registrations = []

        class BluetoothScanningMode:
            ACTIVE = "active"

        bluetooth = ModuleType("homeassistant.components.bluetooth")
        bluetooth.BluetoothScanningMode = BluetoothScanningMode

        def async_register_callback(_hass, callback, _matcher, _mode):
            registrations.append(callback)
            return lambda: None

        bluetooth.async_register_callback = async_register_callback
        with patch.dict(sys.modules, {"homeassistant.components.bluetooth": bluetooth}):
            discovery = async_discover_papagz(SimpleNamespace(), timeout=0.02)
            first_task = asyncio.create_task(anext(discovery))
            await asyncio.sleep(0)
            callback = registrations[0]
            callback(
                SimpleNamespace(
                    address="first-route",
                    name="PAPAGZ#",
                    device=object(),
                    connectable=True,
                ),
                object(),
            )
            callback(
                SimpleNamespace(
                    address="second-route",
                    name="PAPAGZ#",
                    device=object(),
                    connectable=True,
                ),
                object(),
            )
            first = await first_task
            await asyncio.sleep(0.03)
            second = await anext(discovery)
            await discovery.aclose()

        self.assertEqual(first.address, "first-route")
        self.assertEqual(second.address, "second-route")

    async def test_entries_have_independent_coordinator_state(self) -> None:
        first_transport = DiscoveryGatt((b1_for("AAAAAAAAAAAA_0900_CS-Y18KT10N"), A1))
        second_transport = DiscoveryGatt((b1_for("BBBBBBBBBBBB_0900_CS-Y18KT10N"), A1_OFF))
        first_coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(first_transport),
                indication_timeout=0.01,
            ),
        )
        second_coordinator = PAPAGZCoordinator(
            None,
            "address-two",
            client=PapagzClient(
                address="address-two",
                ble_device=object(),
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
                        ble_device=object(),
                        connector=lambda *_args, **_kwargs: _resolved(transport),
                        indication_timeout=0.01,
                    ),
                )
                await coordinator.async_refresh()

                self.assertEqual(PAPAGZClimate(coordinator).hvac_mode, expected)

    async def test_climate_exposes_confirmed_state_and_control_metadata(self) -> None:
        transport = DiscoveryGatt((b1_for("AAAAAAAAAAAA_0900_CS-Y18KT10N"), A1))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()
        entity = PAPAGZClimate(coordinator)

        self.assertEqual(entity.unique_id, "AAAAAAAAAAAA_0900_CS-Y18KT10N")
        self.assertEqual(
            entity._attr_device_info["name"], "Panasonic CS-Y18KT10N (AAAA)"
        )
        self.assertEqual(entity.hvac_mode, HVACMode.HEAT)
        self.assertEqual(
            entity.hvac_modes,
            [HVACMode.OFF, HVACMode.AUTO, HVACMode.COOL, HVACMode.HEAT, HVACMode.DRY, HVACMode.FAN_ONLY],
        )
        self.assertEqual(entity.native_target_temperature, 19.0)
        self.assertEqual(entity.min_temp, 16.0)
        self.assertEqual(entity.max_temp, 30.0)
        self.assertEqual(entity.target_temperature_step, 1.0)
        self.assertIsNone(entity.native_current_temperature)
        self.assertTrue(entity.supported_features & ClimateEntityFeature.TARGET_TEMPERATURE)
        self.assertTrue(entity.supported_features & ClimateEntityFeature.TURN_ON)
        self.assertTrue(entity.supported_features & ClimateEntityFeature.TURN_OFF)

    async def test_all_entities_share_coordinator_base_and_error_translation(self) -> None:
        empty_coordinator = PAPAGZCoordinator(None, "address-one")
        for entity_cls in (
            PAPAGZClimate,
            PAPAGZRescanButton,
            PAPAGZNanoeSwitch,
            PAPAGZIlluminationSwitch,
            PAPAGZAuxHeatSwitch,
            PAPAGZFaultBinarySensor,
            PAPAGZFaultCodeSensor,
            PAPAGZHumiditySensor,
        ):
            with self.assertRaises(ValueError):
                entity_cls(empty_coordinator)

        transport = DiscoveryGatt((B1, A1))
        coordinator = PAPAGZCoordinator(
            None,
            "address-one",
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport),
                indication_timeout=0.01,
            ),
        )
        await coordinator.async_refresh()

        entities = [
            PAPAGZClimate(coordinator),
            PAPAGZRescanButton(coordinator),
            PAPAGZNanoeSwitch(coordinator),
            PAPAGZIlluminationSwitch(coordinator),
            PAPAGZAuxHeatSwitch(coordinator),
            PAPAGZFaultBinarySensor(coordinator),
            PAPAGZFaultCodeSensor(coordinator),
            PAPAGZHumiditySensor(coordinator),
        ]
        for entity in entities:
            self.assertIsInstance(entity, PAPAGZCoordinatorEntity)
            self.assertTrue(entity.available)
            self.assertEqual(entity.device_info, entities[0].device_info)

        self.assertEqual(entities[0].unique_id, "B812DAFA44CC_0900_CS-Y18KT10N")
        self.assertEqual(entities[1].unique_id, "B812DAFA44CC_0900_CS-Y18KT10N_rescan")

        with patch.object(
            coordinator,
            "async_write_command",
            side_effect=CommandValidationError("bad intent"),
        ):
            with self.assertRaises(ServiceValidationError):
                await entities[0].async_turn_on()
            with self.assertRaises(ServiceValidationError):
                await entities[2].async_turn_on()

        with patch.object(
            coordinator,
            "async_write_command",
            side_effect=RuntimeError("boom"),
        ):
            with self.assertRaises(HomeAssistantError):
                await entities[0].async_turn_on()
            with self.assertRaises(HomeAssistantError):
                await entities[2].async_turn_on()

        with patch.object(
            coordinator,
            "async_rescan",
            side_effect=RuntimeError("scan boom"),
        ):
            with self.assertRaises(HomeAssistantError):
                await entities[1].async_press()

    def test_manifest_has_connectable_bluetooth_variants_and_hacs_metadata(self) -> None:
        root = Path(__file__).parents[1]
        manifest = json.loads((root / "custom_components/panasonic_papagz_ble/manifest.json").read_text())

        self.assertEqual(manifest["domain"], "panasonic_papagz_ble")
        self.assertEqual(manifest["name"], "Panasonic PAPAGZ BLE")
        self.assertEqual(manifest["integration_type"], "device")
        self.assertTrue(manifest["config_flow"])
        self.assertEqual(manifest["dependencies"], ["bluetooth", "bluetooth_adapters"])
        self.assertEqual(manifest["requirements"], ["bleak-retry-connector>=3.5.0"])
        self.assertEqual(manifest["codeowners"], ["@jon-walton"])
        self.assertIn("/issues", manifest["issue_tracker"])
        self.assertTrue({rule["local_name"] for rule in manifest["bluetooth"]} >= {
            "PAPAGZ-CS*",
            "PAPAGZ-CZ*",
            "PAPAGZ#*",
        })
        self.assertTrue(all(rule["connectable"] for rule in manifest["bluetooth"]))
        hacs = json.loads((root / "hacs.json").read_text())
        self.assertFalse(hacs["content_in_root"])
        self.assertTrue(hacs["render_readme"])
        self.assertTrue((root / "custom_components/panasonic_papagz_ble/manifest.json").is_file())
        strings = json.loads(
            (root / "custom_components/panasonic_papagz_ble/strings.json").read_text()
        )
        translation = json.loads(
            (
                root
                / "custom_components/panasonic_papagz_ble/translations/en.json"
            ).read_text()
        )
        self.assertEqual(
            strings["entity"]["button"]["rescan"]["name"],
            "Rescan BLE route",
        )
        self.assertEqual(
            translation["entity"]["button"]["rescan"]["name"],
            "Rescan BLE route",
        )
        expected_diagnostics = {
            "fault": "Fault",
            "fault_code": "Fault code",
            "humidity": "Humidity",
        }
        for translation_document in (strings, translation):
            self.assertEqual(
                translation_document["entity"]["binary_sensor"]["fault"]["name"],
                expected_diagnostics["fault"],
            )
            for key in ("fault_code", "humidity"):
                self.assertEqual(
                    translation_document["entity"]["sensor"][key]["name"],
                    expected_diagnostics[key],
                )
            state_attributes = translation_document["entity"]["climate"]["papagz"][
                "state_attributes"
            ]
            self.assertEqual(
                set(state_attributes["fan_mode"]["state"].keys()),
                {"auto", "quiet", "low", "medium", "high", "turbo"},
            )
            self.assertEqual(
                set(state_attributes["swing_mode"]["state"].keys()),
                {"auto", "swing", "pos_1", "pos_2", "pos_3", "pos_4", "pos_5", "stop"},
            )
            self.assertEqual(
                set(state_attributes["swing_horizontal_mode"]["state"].keys()),
                {
                    "auto",
                    "swing",
                    "center",
                    "far_left",
                    "mid_left",
                    "mid_right",
                    "far_right",
                    "wide",
                    "stop",
                },
            )
        friendly_label = "Beep when sending a command"
        self.assertEqual(
            strings["options"]["step"]["init"]["data"]["beep_on_command"],
            friendly_label,
        )
        self.assertEqual(
            translation["options"]["step"]["init"]["data"]["beep_on_command"],
            friendly_label,
        )
        diagnostics_label = "Enable protocol diagnostics"
        self.assertEqual(
            strings["options"]["step"]["init"]["data"]["protocol_diagnostics"],
            diagnostics_label,
        )
        self.assertEqual(
            translation["options"]["step"]["init"]["data"][
                "protocol_diagnostics"
            ],
            diagnostics_label,
        )

    async def test_coalesced_transitions_do_not_reject_against_pre_coalesce_state(
        self,
    ) -> None:
        # 1. turn_on + set_fan_mode("high") from confirmed OFF
        off_cool = A1_OFF.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000142")
        )
        fan_confirm = A1.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000142")
        ).replace(bytes.fromhex("a0000141"), bytes.fromhex("a0000136"))
        transport_fan = ControlGatt(
            initial_state=off_cool, confirmations=(fan_confirm,)
        )
        coordinator_fan = PAPAGZCoordinator(
            SimpleNamespace(),
            "address-one",
            command_coalesce_delay=0.02,
            beep_on_command=False,
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport_fan),
                indication_timeout=0.01,
            ),
        )
        await coordinator_fan.async_refresh()
        climate_fan = PAPAGZClimate(coordinator_fan)
        await asyncio.gather(
            climate_fan.async_turn_on(),
            climate_fan.async_set_fan_mode("high"),
        )
        self.assertEqual(
            transport_fan.writes[0][1],
            bytes.fromhex("a00802a000013680000130"),
        )
        self.assertTrue(coordinator_fan.data.state.power)
        self.assertEqual(coordinator_fan.data.state.fan, FanMode.HIGH)

        # 2. set_hvac_mode(HEAT) + aux_heat.turn_on from confirmed OFF Cool
        aux_confirm = A1.replace(
            bytes.fromhex("6c010100"), bytes.fromhex("6c010101")
        )
        transport_aux = ControlGatt(
            initial_state=off_cool, confirmations=(aux_confirm,)
        )
        coordinator_aux = PAPAGZCoordinator(
            SimpleNamespace(),
            "address-one",
            command_coalesce_delay=0.02,
            beep_on_command=False,
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport_aux),
                indication_timeout=0.01,
            ),
        )
        await coordinator_aux.async_refresh()
        climate_aux = PAPAGZClimate(coordinator_aux)
        aux_switch = PAPAGZAuxHeatSwitch(coordinator_aux)
        await asyncio.gather(
            climate_aux.async_set_hvac_mode(HVACMode.HEAT),
            aux_switch.async_turn_on(),
        )
        self.assertEqual(
            transport_aux.writes[0][1],
            bytes.fromhex("a01405b300011380000130b00001436c010101c4010100"),
        )
        self.assertTrue(coordinator_aux.data.state.aux_heat)

        # 3. set_hvac_mode(COOL) + set_preset_mode("boost") from confirmed OFF Fan
        off_fan = A1_OFF.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000145")
        )
        boost_confirm = A1.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000142")
        ).replace(bytes.fromhex("6f010100"), bytes.fromhex("6f010101"))
        transport_boost = ControlGatt(
            initial_state=off_fan, confirmations=(boost_confirm,)
        )
        coordinator_boost = PAPAGZCoordinator(
            SimpleNamespace(),
            "address-one",
            command_coalesce_delay=0.02,
            beep_on_command=False,
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport_boost),
                indication_timeout=0.01,
            ),
        )
        await coordinator_boost.async_refresh()
        climate_boost = PAPAGZClimate(coordinator_boost)
        await asyncio.gather(
            climate_boost.async_set_hvac_mode(HVACMode.COOL),
            climate_boost.async_set_preset_mode("boost"),
        )
        self.assertEqual(
            transport_boost.writes[0][1],
            bytes.fromhex(
                "a02008"
                "b0000142b30001136c010100c4010100"
                "6f0101016e0101006d01010080000130"
            ),
        )
        self.assertEqual(coordinator_boost.data.state.preset_mode, PresetMode.BOOST)

        # 4. Post-coalesce rejections (Sleep + Fan-only, turn_off + aux_heat)
        on_cool = A1.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000142")
        )
        transport_invalid = ControlGatt(initial_state=on_cool, confirmations=())
        coordinator_invalid = PAPAGZCoordinator(
            SimpleNamespace(),
            "address-one",
            command_coalesce_delay=0.02,
            beep_on_command=False,
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport_invalid),
                indication_timeout=0.01,
            ),
        )
        await coordinator_invalid.async_refresh()
        climate_invalid = PAPAGZClimate(coordinator_invalid)
        with self.assertRaisesRegex(ServiceValidationError, "fan-only"):
            await asyncio.gather(
                climate_invalid.async_set_hvac_mode(HVACMode.FAN_ONLY),
                climate_invalid.async_set_preset_mode("sleep"),
            )
        self.assertEqual(transport_invalid.writes, [])

    async def test_coalesced_compounds_confirm_without_split_brain_at_fake_gatt_seam(
        self,
    ) -> None:
        # 1. turn_on + nanoeX in confirmed OFF Cool (previously misclassified as standalone Fan)
        off_cool = A1_OFF.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000142")
        )
        nanoe_confirm = (
            A1.replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000142"))
            .replace(bytes.fromhex("f201020000"), bytes.fromhex("f201022000"))
        )
        transport_nanoe = ControlGatt(
            initial_state=off_cool, confirmations=(nanoe_confirm,)
        )
        coordinator_nanoe = PAPAGZCoordinator(
            SimpleNamespace(),
            "address-one",
            command_coalesce_delay=0.02,
            beep_on_command=False,
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport_nanoe),
                indication_timeout=0.01,
            ),
        )
        await coordinator_nanoe.async_refresh()
        await asyncio.gather(
            PAPAGZClimate(coordinator_nanoe).async_turn_on(),
            PAPAGZNanoeSwitch(coordinator_nanoe).async_turn_on(),
        )
        self.assertEqual(
            transport_nanoe.writes[0][1],
            bytes.fromhex("a0110480000130b0000142f201022000c4010100"),
        )
        self.assertTrue(coordinator_nanoe.data.state.power)
        self.assertEqual(coordinator_nanoe.data.state.mode, HvacMode.COOL)
        self.assertTrue(coordinator_nanoe.data.state.nanoe)
        self.assertFalse(coordinator_nanoe.data.state.alone_nanoe)

        # 2. Sleep + mode + target temperature
        on_cool = A1.replace(
            bytes.fromhex("b0000143"), bytes.fromhex("b0000142")
        )
        sleep_confirm = (
            A1.replace(bytes.fromhex("b3000113"), bytes.fromhex("b3000116"))
            .replace(bytes.fromhex("6d010100"), bytes.fromhex("6d010101"))
            .replace(bytes.fromhex("a0000141"), bytes.fromhex("a0000131"))
            .replace(bytes.fromhex("c1010100"), bytes.fromhex("c1010101"))
        )
        transport_sleep = ControlGatt(
            initial_state=on_cool, confirmations=(sleep_confirm,)
        )
        coordinator_sleep = PAPAGZCoordinator(
            SimpleNamespace(),
            "address-one",
            command_coalesce_delay=0.02,
            beep_on_command=False,
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport_sleep),
                indication_timeout=0.01,
            ),
        )
        await coordinator_sleep.async_refresh()
        climate_sleep = PAPAGZClimate(coordinator_sleep)
        await asyncio.gather(
            climate_sleep.async_set_temperature(
                temperature=22, hvac_mode=HVACMode.HEAT
            ),
            climate_sleep.async_set_preset_mode("sleep"),
        )
        self.assertEqual(
            transport_sleep.writes[0][1],
            bytes.fromhex(
                "a0280a"
                "6d0101016f0101006e010100a000013180000130c1010101"
                "b00001436c010101c4010100b3000116"
            ),
        )
        self.assertEqual(coordinator_sleep.data.state.mode, HvacMode.HEAT)
        self.assertEqual(coordinator_sleep.data.state.target_temperature, 22)
        self.assertEqual(coordinator_sleep.data.state.preset_mode, PresetMode.SLEEP)

        # 3. Boost + fan speed and Moist Cool + fan speed
        boost_fan_confirm = (
            on_cool.replace(bytes.fromhex("6f010100"), bytes.fromhex("6f010101"))
            .replace(bytes.fromhex("a0000141"), bytes.fromhex("a0000136"))
        )
        transport_bf = ControlGatt(
            initial_state=on_cool, confirmations=(boost_fan_confirm,)
        )
        coordinator_bf = PAPAGZCoordinator(
            SimpleNamespace(),
            "address-one",
            command_coalesce_delay=0.02,
            beep_on_command=False,
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport_bf),
                indication_timeout=0.01,
            ),
        )
        await coordinator_bf.async_refresh()
        climate_bf = PAPAGZClimate(coordinator_bf)
        await asyncio.gather(
            climate_bf.async_set_preset_mode("boost"),
            climate_bf.async_set_fan_mode("high"),
        )
        self.assertEqual(
            transport_bf.writes[0][1],
            bytes.fromhex(
                "a02409"
                "b0000142b30001136c010100c4010100"
                "6f0101016e0101006d01010080000130a0000136"
            ),
        )
        self.assertEqual(coordinator_bf.data.state.preset_mode, PresetMode.BOOST)
        self.assertEqual(coordinator_bf.data.state.fan, FanMode.HIGH)

        moist_fan_confirm = (
            on_cool.replace(bytes.fromhex("6e010100"), bytes.fromhex("6e010101"))
            .replace(bytes.fromhex("a0000141"), bytes.fromhex("a0000132"))
        )
        transport_mf = ControlGatt(
            initial_state=on_cool, confirmations=(moist_fan_confirm,)
        )
        coordinator_mf = PAPAGZCoordinator(
            SimpleNamespace(),
            "address-one",
            command_coalesce_delay=0.02,
            beep_on_command=False,
            client=PapagzClient(
                address="address-one",
                ble_device=object(),
                connector=lambda *_args, **_kwargs: _resolved(transport_mf),
                indication_timeout=0.01,
            ),
        )
        await coordinator_mf.async_refresh()
        climate_mf = PAPAGZClimate(coordinator_mf)
        await asyncio.gather(
            climate_mf.async_set_preset_mode("moist_cool"),
            climate_mf.async_set_fan_mode("low"),
        )
        self.assertEqual(
            transport_mf.writes[0][1],
            bytes.fromhex(
                "a02409"
                "80000130b00001426e0101016f010100"
                "6d010100c4010100b30001136c010100a0000132"
            ),
        )
        self.assertEqual(coordinator_mf.data.state.preset_mode, PresetMode.MOIST_COOL)
        self.assertEqual(coordinator_mf.data.state.fan, FanMode.LOW)


if __name__ == "__main__":
    unittest.main()
