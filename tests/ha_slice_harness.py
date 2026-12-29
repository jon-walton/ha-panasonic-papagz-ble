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


class FakeNumberEntity(FakeEntity):
    _attr_device_class = None
    _attr_mode = None
    _attr_native_min_value = None
    _attr_native_max_value = None
    _attr_native_step = None
    _attr_native_unit_of_measurement = None

    @property
    def device_class(self):
        return self._attr_device_class

    @property
    def mode(self):
        return self._attr_mode

    @property
    def native_min_value(self):
        return self._attr_native_min_value

    @property
    def native_max_value(self):
        return self._attr_native_max_value

    @property
    def native_step(self):
        return self._attr_native_step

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


class UnitOfTime:
    MINUTES = "min"


class NumberDeviceClass:
    DURATION = "duration"


class NumberMode:
    AUTO = "auto"
    BOX = "box"
    SLIDER = "slider"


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
        "homeassistant.helpers.storage": ModuleType(
            "homeassistant.helpers.storage"
        ),
        "homeassistant.components": ModuleType("homeassistant.components"),
        "homeassistant.components.button": ModuleType("homeassistant.components.button"),
        "homeassistant.components.number": ModuleType("homeassistant.components.number"),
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
    modules["homeassistant.components.number"].NumberEntity = FakeNumberEntity
    modules["homeassistant.components.number"].NumberDeviceClass = NumberDeviceClass
    modules["homeassistant.components.number"].NumberMode = NumberMode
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
    class FakeStore:
        def __init__(
            self, hass, version: int, key: str, *, atomic_writes: bool = False
        ) -> None:
            self._hass = hass
            self.version = version
            self.key = key
            self.atomic_writes = atomic_writes

        def _bucket(self) -> dict:
            storage = getattr(self._hass, "_fake_storage", None)
            if storage is None:
                storage = {}
                setattr(self._hass, "_fake_storage", storage)
            return storage

        def _maybe_raise(self, op: str) -> None:
            errors = getattr(self._hass, "_fake_storage_errors", None)
            if isinstance(errors, dict) and op in errors:
                exc = errors[op]
                if exc is not None:
                    raise exc

        async def async_load(self):
            self._maybe_raise("load")
            raw = self._bucket().get(self.key)
            return json.loads(json.dumps(raw)) if raw is not None else None

        async def async_save(self, data) -> None:
            self._maybe_raise("save")
            self._bucket()[self.key] = json.loads(json.dumps(data))

        async def async_remove(self) -> None:
            self._maybe_raise("remove")
            self._bucket().pop(self.key, None)

    modules["homeassistant.helpers.storage"].Store = FakeStore
    modules["homeassistant.const"].EVENT_HOMEASSISTANT_STOP = "homeassistant_stop"
    modules["homeassistant.const"].UnitOfTemperature = UnitOfTemperature
    modules["homeassistant.const"].UnitOfTime = UnitOfTime
    modules["homeassistant.const"].PERCENTAGE = "%"
    modules["homeassistant.const"].Platform = SimpleNamespace(
        CLIMATE="climate",
        BUTTON="button",
        SWITCH="switch",
        NUMBER="number",
        BINARY_SENSOR="binary_sensor",
        SENSOR="sensor",
    )
    modules["homeassistant.helpers.entity"].EntityCategory = EntityCategory
    sys.modules.update(modules)


from custom_components.panasonic_papagz_ble import (  # noqa: E402
    async_migrate_entry,
    async_remove_entry,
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
    PAPAGZTimerOffSwitch,
    PAPAGZTimerOnSwitch,
)
from custom_components.panasonic_papagz_ble.number import (  # noqa: E402
    PAPAGZTimerOffMinutesNumber,
    PAPAGZTimerOnMinutesNumber,
    async_setup_entry as async_setup_numbers,
)
from custom_components.panasonic_papagz_ble.binary_sensor import (  # noqa: E402
    PAPAGZFaultBinarySensor,
    PAPAGZRunForbiddenBinarySensor,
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


async def _resolved(value):
    return value


