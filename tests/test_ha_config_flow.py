from ha_slice_harness import *  # noqa: F403
from ha_slice_harness import _resolved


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
            ("climate", "button", "switch", "number", "binary_sensor", "sensor"),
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



if __name__ == "__main__":
    unittest.main()
