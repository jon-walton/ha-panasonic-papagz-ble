from ha_slice_harness import *  # noqa: F403
from ha_slice_harness import _resolved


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



if __name__ == "__main__":
    unittest.main()
