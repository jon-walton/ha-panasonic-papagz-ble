from dataclasses import replace
import unittest

from custom_components.panasonic_papagz_ble.protocol import (
    FanMode,
    CommandIntent,
    OptionalSwitchState,
    PresetMode,
    HvacMode,
    MalformedFrameError,
    VanePosition,
    decode_capabilities,
    decode_confirmed_state,
    decode_identity,
    encode_command,
    plan_command,
    PlannedCommand,
    ProtocolError,
)


class IdentityTests(unittest.TestCase):
    def test_decodes_golden_b1_identity(self) -> None:
        frame = bytes.fromhex(
            "b12c017b22446576494422203a20224238313244414641343443435f"
            "303930305f43532d5931384b5431304e22207d"
        )

        identity = decode_identity(frame)

        self.assertEqual(identity.dev_id, "B812DAFA44CC_0900_CS-Y18KT10N")
        self.assertEqual(identity.mac, "B8:12:DA:FA:44:CC")
        self.assertEqual(identity.category, "0900")
        self.assertEqual(identity.model, "CS-Y18KT10N")


class CapabilityTests(unittest.TestCase):
    def test_decodes_golden_cs_y18kt10n_capabilities(self) -> None:
        capabilities = decode_capabilities("0,83,228,46,0,0")

        self.assertEqual(capabilities.values, (0, 83, 228, 46, 0, 0))
        self.assertEqual(capabilities.temperature_step, 1.0)
        self.assertTrue(capabilities.long_fan_scale)
        self.assertTrue(capabilities.has_vertical_vane_positions)
        self.assertTrue(capabilities.has_horizontal_vane_positions)
        self.assertTrue(capabilities.supports_nanoe)
        self.assertTrue(capabilities.supports_moist_cool)
        self.assertTrue(capabilities.supports_powerful)
        self.assertTrue(capabilities.supports_sleep)
        self.assertTrue(capabilities.supports_self_clean)
        self.assertTrue(capabilities.supports_illumination)
        self.assertTrue(capabilities.supports_sterilization)
        self.assertTrue(capabilities.supports_aux_heat)
        self.assertTrue(capabilities.supports_relative_timer)
        self.assertFalse(capabilities.supports_fresh_air)
        self.assertEqual(
            capabilities.fan_modes,
            (
                FanMode.AUTO,
                FanMode.QUIET,
                FanMode.LOW,
                FanMode.MEDIUM,
                FanMode.HIGH,
                FanMode.TURBO,
            ),
        )
        self.assertEqual(
            capabilities.vertical_vane_modes,
            (
                VanePosition.AUTO,
                VanePosition.SWING,
                VanePosition.POS_1,
                VanePosition.POS_2,
                VanePosition.POS_3,
                VanePosition.POS_4,
                VanePosition.POS_5,
                VanePosition.STOP,
            ),
        )
        self.assertEqual(
            capabilities.horizontal_vane_modes,
            (
                VanePosition.AUTO,
                VanePosition.SWING,
                VanePosition.CENTER,
                VanePosition.FAR_LEFT,
                VanePosition.MID_LEFT,
                VanePosition.MID_RIGHT,
                VanePosition.FAR_RIGHT,
                VanePosition.WIDE,
                VanePosition.STOP,
            ),
        )

    def test_omits_capability_unsupported_fan_and_vane_choices(self) -> None:
        short_fan = decode_capabilities("2,83,228,46,0,0")
        no_horizontal = decode_capabilities("0,67,228,46,0,0")

        # The short-scale bit is evidence-backed, but its public wire mapping is not.
        self.assertEqual(short_fan.fan_modes, ())
        self.assertEqual(no_horizontal.horizontal_vane_modes, ())

    def test_preserves_mode_specific_powerful_capabilities(self) -> None:
        cool_only = decode_capabilities("0,83,132,46,0,0")
        heat_only = decode_capabilities("0,83,68,46,0,0")

        self.assertTrue(cool_only.supports_strong_cool)
        self.assertFalse(cool_only.supports_strong_heat)
        self.assertFalse(heat_only.supports_strong_cool)
        self.assertTrue(heat_only.supports_strong_heat)
        self.assertIn(PresetMode.BOOST, cool_only.preset_modes_for_mode(HvacMode.COOL))
        self.assertNotIn(PresetMode.BOOST, cool_only.preset_modes_for_mode(HvacMode.HEAT))
        self.assertNotIn(PresetMode.BOOST, heat_only.preset_modes_for_mode(HvacMode.COOL))
        self.assertIn(PresetMode.BOOST, heat_only.preset_modes_for_mode(HvacMode.HEAT))

    def test_scales_raw_temperature_using_declared_circle_steps(self) -> None:
        capabilities = decode_capabilities("4,83,228,46,0,0")

        self.assertEqual(capabilities.temperature_step, 0.5)
        self.assertEqual(capabilities.decode_temperature(38), 19.0)

    def test_supports_sleep_from_either_sleep_capability_bit(self) -> None:
        primary_only = decode_capabilities("0,83,228,46,0,0")
        alt_only = decode_capabilities("0,83,16,46,0,0")
        neither = decode_capabilities("0,83,196,46,0,0")

        self.assertTrue(primary_only.supports_sleep)
        self.assertTrue(alt_only.supports_sleep)
        self.assertFalse(neither.supports_sleep)
        self.assertIn(PresetMode.SLEEP, alt_only.preset_modes)
        self.assertNotIn(PresetMode.SLEEP, neither.preset_modes)


class ConfirmedStateTests(unittest.TestCase):
    def test_decodes_golden_a1_confirmed_state(self) -> None:
        frame = bytes.fromhex(
            "a17715"
            "8000013084000a2a00000b01000000000088000142a0000141b0000143"
            "b30001130d0101431201030000006b0101006c0101016d0101006e010100"
            "6f0101007f011443532d3234000053e42e0000000a000000000000c0010100"
            "c1010100c4010100c80103000168c90103000168f201022000f4010141"
        )

        state = decode_confirmed_state(frame)

        self.assertTrue(state.power)
        self.assertEqual(state.mode, HvacMode.HEAT)
        self.assertEqual(state.target_temperature, 19.0)
        self.assertEqual(state.fan, FanMode.AUTO)
        self.assertEqual(state.vertical_vane, VanePosition.POS_1)
        self.assertEqual(state.horizontal_vane, VanePosition.CENTER)
        self.assertTrue(state.nanoe)
        self.assertFalse(state.alone_nanoe)
        self.assertTrue(state.illumination)
        self.assertEqual(state.properties[0xC101], b"\x00")
        self.assertTrue(state.aux_heat)
        self.assertFalse(state.fault_active)
        self.assertEqual(state.error_code, "0000")
        self.assertEqual(state.run_forbidden, 0)
        self.assertFalse(state.timer_on_enabled)
        self.assertEqual(state.timer_on_minutes, 360)
        self.assertFalse(state.timer_off_enabled)
        self.assertEqual(state.timer_off_minutes, 360)
        self.assertIsNone(state.humidity)
        self.assertNotIn(0x7A01, state.unknown_properties)

    def test_decodes_illumination_as_lit_for_raw_zero_and_dim_for_raw_one(self) -> None:
        frame = bytes.fromhex(
            "a17715"
            "8000013084000a2a00000b01000000000088000142a0000141b0000143"
            "b30001130d0101431201030000006b0101006c0101016d0101006e010100"
            "6f0101007f011443532d3234000053e42e0000000a000000000000c0010100"
            "c1010100c4010100c80103000168c90103000168f201022000f4010141"
        )
        dim = frame.replace(bytes.fromhex("c1010100"), bytes.fromhex("c1010101"))

        self.assertTrue(decode_confirmed_state(frame).illumination)
        self.assertFalse(decode_confirmed_state(dim).illumination)
        self.assertEqual(decode_confirmed_state(dim).properties[0xC101], b"\x01")

    def test_presets_use_deterministic_priority_while_retaining_raw_conflicts(self) -> None:
        frame = bytes.fromhex(
            "a17715"
            "8000013084000a2a00000b01000000000088000142a0000141b0000143"
            "b30001130d0101431201030000006b0101006c0101016d0101016e010101"
            "6f0101017f011443532d3234000053e42e0000000a000000000000c0010100"
            "c1010100c4010100c80103000168c90103000168f201022000f4010141"
        )

        state = decode_confirmed_state(frame)

        self.assertEqual(state.preset_mode, PresetMode.SLEEP)
        self.assertTrue(state.sleep)
        self.assertTrue(state.moist_cool)
        self.assertTrue(state.boost)
        self.assertEqual(state.properties[0x6D01], b"\x01")
        self.assertEqual(state.properties[0x6E01], b"\x01")
        self.assertEqual(state.properties[0x6F01], b"\x01")

        moist = frame.replace(bytes.fromhex("6d010101"), bytes.fromhex("6d010100"))
        self.assertEqual(
            decode_confirmed_state(moist).preset_mode, PresetMode.MOIST_COOL
        )
        boost = moist.replace(bytes.fromhex("6e010101"), bytes.fromhex("6e010100"))
        self.assertEqual(decode_confirmed_state(boost).preset_mode, PresetMode.BOOST)

    def test_normalizes_intermediate_long_scale_fan_values(self) -> None:
        frame = bytes.fromhex(
            "a17715"
            "8000013084000a2a00000b01000000000088000142a0000141b0000143"
            "b30001130d0101431201030000006b0101006c0101016d0101006e010100"
            "6f0101007f011443532d3234000053e42e0000000a000000000000c0010100"
            "c1010100c4010100c80103000168c90103000168f201022000f4010141"
        )

        low = frame.replace(bytes.fromhex("a0000141"), bytes.fromhex("a0000133"))
        medium = frame.replace(bytes.fromhex("a0000141"), bytes.fromhex("a0000135"))

        self.assertEqual(decode_confirmed_state(low).fan, FanMode.LOW)
        self.assertEqual(decode_confirmed_state(medium).fan, FanMode.MEDIUM)

    def test_decodes_ascii_vendor_error_codes_without_hex_doubling(self) -> None:
        frame = bytes.fromhex(
            "a17715"
            "8000013084000a2a00000b01000000000088000142a0000141b0000143"
            "b30001130d0101431201030000006b0101006c0101016d0101006e010100"
            "6f0101007f011443532d3234000053e42e0000000a000000000000c0010100"
            "c1010100c4010100c80103000168c90103000168f201022000f4010141"
        )

        h11 = frame.replace(
            bytes.fromhex("84000a2a00000b010000000000"),
            bytes.fromhex("84000a2a00000b010048313100"),
        )
        f99 = frame.replace(
            bytes.fromhex("84000a2a00000b010000000000"),
            bytes.fromhex("84000a2a00000b010046393900"),
        )

        self.assertEqual(decode_confirmed_state(h11).error_code, "H11")
        self.assertEqual(decode_confirmed_state(f99).error_code, "F99")

    def test_decodes_only_valid_observed_humidity_values(self) -> None:
        base = bytes.fromhex(
            "8000013084000a2a00000b01000000000088000142a0000141b0000143"
            "b30001130d0101431201030000006b0101006c0101016d0101006e010100"
            "6f0101007f011443532d3234000053e42e0000000a000000000000c0010100"
            "c1010100c4010100c80103000168c90103000168f201022000f4010141"
        )
        for raw, expected in ((0, 0), (37, 37), (100, 100), (255, None)):
            with self.subTest(raw=raw):
                payload = base + bytes.fromhex("7a0101") + bytes((raw,))
                frame = b"\xa1" + bytes((len(payload), 22)) + payload

                self.assertEqual(decode_confirmed_state(frame).humidity, expected)

    def test_decodes_second_golden_temperature_and_vane_values(self) -> None:
        unit_one = bytes.fromhex(
            "a17715"
            "8000013084000a2a00000b01000000000088000142a0000141b0000143"
            "b30001130d0101431201030000006b0101006c0101016d0101006e010100"
            "6f0101007f011443532d3234000053e42e0000000a000000000000c0010100"
            "c1010100c4010100c80103000168c90103000168f201022000f4010141"
        )
        unit_two = unit_one.replace(bytes.fromhex("b3000113"), bytes.fromhex("b3000114")).replace(
            bytes.fromhex("f4010141"), bytes.fromhex("f4010142")
        )

        state = decode_confirmed_state(unit_two)

        self.assertEqual(state.target_temperature, 20.0)
        self.assertEqual(state.vertical_vane, VanePosition.POS_5)

    def test_with_retained_optional_state_preserves_omitted_epcs_without_synthesizing_raw(
        self,
    ) -> None:
        base_payload = bytes.fromhex(
            "8000013084000a2a00000b01004831310188000141a0000141b0000143"
            "b30001130d0101431201030000006b0101006c0101016d0101006e010100"
            "6f0101017a0101377f011443532d3234000053e42e0000000a000000000000c0010100"
            "c1010100c4010100c80103000168c90103000168f201022000f4010141"
        )
        full_frame = b"\xa1" + bytes((len(base_payload), 22)) + base_payload
        previous = decode_confirmed_state(full_frame)

        minimal_payload = bytes.fromhex(
            "80000130a0000141b0000143b30001150d010143f4010141"
        )
        partial_frame = b"\xa1" + bytes((len(minimal_payload), 6)) + minimal_payload
        retained = decode_confirmed_state(partial_frame).with_retained_optional_state(
            previous
        )

        self.assertTrue(retained.aux_heat)
        self.assertTrue(retained.illumination)
        self.assertTrue(retained.fault_active)
        self.assertEqual(retained.error_code, "H11")
        self.assertEqual(retained.run_forbidden, 1)
        self.assertEqual(retained.humidity, 55)
        self.assertTrue(retained.boost)
        self.assertFalse(retained.sleep)
        self.assertFalse(retained.moist_cool)
        self.assertTrue(retained.nanoe)
        self.assertFalse(retained.alone_nanoe)
        self.assertEqual(set(retained.properties), {0x8000, 0xA000, 0xB000, 0xB300, 0x0D01, 0xF401})
        self.assertEqual(retained.unknown_properties, {})

        unavailable_humidity_payload = minimal_payload + bytes.fromhex("7a0101ff")
        unavailable_humidity_frame = (
            b"\xa1" + bytes((len(unavailable_humidity_payload), 7)) + unavailable_humidity_payload
        )
        retained_unavailable = decode_confirmed_state(
            unavailable_humidity_frame
        ).with_retained_optional_state(previous)
        self.assertIsNone(retained_unavailable.humidity)


class CommandEncodingTests(unittest.TestCase):
    def test_encodes_exact_compound_heat_temperature_frame_with_beep(self) -> None:
        for confirmed_aux, raw in ((False, "00"), (True, "01")):
            with self.subTest(confirmed_aux=confirmed_aux):
                frame = encode_command(
                    CommandIntent(
                        power=True,
                        mode=HvacMode.HEAT,
                        target_temperature=21,
                    ),
                    confirmed_aux_heat=confirmed_aux,
                    beep=True,
                )

                self.assertEqual(
                    frame.hex(),
                    f"a01806b300011580000130b00001436c0101{raw}c4010100d0000141",
                )

    def test_encodes_exact_silent_compound_heat_temperature_frame(self) -> None:
        for confirmed_aux, raw in ((False, "00"), (True, "01")):
            with self.subTest(confirmed_aux=confirmed_aux):
                frame = encode_command(
                    CommandIntent(
                        power=True,
                        mode=HvacMode.HEAT,
                        target_temperature=21,
                    ),
                    confirmed_aux_heat=confirmed_aux,
                    beep=False,
                )

                self.assertEqual(
                    frame.hex(),
                    f"a01405b300011580000130b00001436c0101{raw}c4010100",
                )

    def test_encodes_exact_power_frames_with_beep(self) -> None:
        self.assertEqual(encode_command(CommandIntent(power=True), beep=True).hex(), "a0080280000130d0000141")
        self.assertEqual(encode_command(CommandIntent(power=False), beep=True).hex(), "a0080280000131d0000141")

    def test_encodes_illumination_with_raw_zero_for_public_on(self) -> None:
        self.assertEqual(
            encode_command(CommandIntent(illumination=True), beep=False).hex(),
            "a00401c1010100",
        )
        self.assertEqual(
            encode_command(CommandIntent(illumination=False), beep=False).hex(),
            "a00401c1010101",
        )

    def test_encodes_mode_request_as_vendor_compound_with_confirmed_temperature(self) -> None:
        self.assertEqual(
            encode_command(
                CommandIntent(mode=HvacMode.COOL),
                confirmed_target_temperature=19,
                beep=False,
            ).hex(),
            "a01004b300011380000130b0000142c4010100",
        )


class MalformedInputTests(unittest.TestCase):
    def test_b1_declared_frame_length_is_validated_deterministically(self) -> None:
        with self.assertRaisesRegex(
            MalformedFrameError,
            r"B1 frame length mismatch: declared payload length 5 requires 8 total bytes, got 6",
        ):
            decode_identity(b"\xB1\x05\x01{\")")

    def test_declared_frame_length_is_validated_deterministically(self) -> None:
        with self.assertRaisesRegex(
            MalformedFrameError,
            r"A1 frame length mismatch: declared payload length 5 requires 8 total bytes, got 4",
        ):
            decode_confirmed_state(b"\xA1\x05\x01\x80")

    def test_truncated_tlv_fails_deterministically(self) -> None:
        with self.assertRaisesRegex(
            MalformedFrameError,
            r"TLV 0x8000 at payload offset 0 is truncated: declared value length 1, got 0",
        ):
            decode_confirmed_state(b"\xA1\x03\x01\x80\x00\x01")

    def test_declared_property_count_is_validated_deterministically(self) -> None:
        frame = bytes.fromhex("a1040280000130")
        with self.assertRaisesRegex(
            MalformedFrameError,
            r"property count mismatch: declared 2, decoded 1",
        ):
            decode_confirmed_state(frame)

    def test_capability_shape_is_validated_deterministically(self) -> None:
        with self.assertRaisesRegex(
            MalformedFrameError,
            r"capability payload must contain 6 comma-separated integers, got 5",
        ):
            decode_capabilities("0,83,228,46,0")

    def test_humidity_requires_one_byte_in_the_supported_range(self) -> None:
        payload = bytes.fromhex(
            "80000130b0000143b3000113a0000141f40101410d010143"
        )
        for humidity, message in (
            (b"\x25\x00", "must be 1 byte, got 2"),
            (b"\x65", "unsupported value 0x65"),
        ):
            with self.subTest(humidity=humidity):
                invalid = payload + bytes.fromhex("7a01") + bytes((len(humidity),)) + humidity
                frame = b"\xa1" + bytes((len(invalid), 7)) + invalid
                with self.assertRaisesRegex(MalformedFrameError, message):
                    decode_confirmed_state(frame)

    def test_unknown_epc_is_retained_without_breaking_known_state(self) -> None:
        payload = bytes.fromhex(
            "80000130b0000143b3000113a0000141f40101410d010143fefe02abcd"
        )
        frame = b"\xa1" + bytes((len(payload), 7)) + payload

        state = decode_confirmed_state(frame)

        self.assertEqual(state.mode, HvacMode.HEAT)
        self.assertEqual(state.unknown_properties[0xFEFE], bytes.fromhex("abcd"))


class CommandPlanningTests(unittest.TestCase):
    def _golden_state(self, *, power: bool = False, mode: HvacMode = HvacMode.HEAT, aux_heat: bool = False) -> object:
        return decode_confirmed_state(
            bytes.fromhex(
                "a1290a800001"
                + ("30" if power else "31")
                + "b00001"
                + f"{ {HvacMode.AUTO: 0x41, HvacMode.COOL: 0x42, HvacMode.HEAT: 0x43, HvacMode.DRY: 0x44, HvacMode.FAN_ONLY: 0x45}[mode]:02x}"
                + "b3000113a0000141f40101410d010143f201020000c4010100c10101006c0101"
                + ("01" if aux_heat else "00")
            )
        )

    def test_plan_command_returns_frame_and_expected_and_validates_capabilities(self) -> None:
        caps = decode_capabilities("0,83,228,46,0,0")
        state = self._golden_state(power=False, mode=HvacMode.COOL)

        planned = plan_command(
            CommandIntent(mode=HvacMode.HEAT, target_temperature=24),
            confirmed_state=state,
            capabilities=caps,
            beep=True,
        )

        self.assertIsInstance(planned, PlannedCommand)
        self.assertEqual(
            planned.frame.hex(),
            "a01806b300011880000130b00001436c010100c4010100d0000141",
        )
        self.assertEqual(
            planned.expected,
            CommandIntent(
                power=True,
                mode=HvacMode.HEAT,
                target_temperature=24,
                alone_nanoe=False,
                aux_heat=False,
            ),
        )

        minimal_caps = decode_capabilities("2,128,0,0,0,0")
        for intent in (
            CommandIntent(fan=FanMode.LOW),
            CommandIntent(vertical_vane=VanePosition.POS_1),
            CommandIntent(horizontal_vane=VanePosition.AUTO),
            CommandIntent(preset=PresetMode.BOOST),
            CommandIntent(nanoe=True),
            CommandIntent(illumination=True),
            CommandIntent(aux_heat=True),
        ):
            with self.subTest(intent=intent):
                with self.assertRaises(ProtocolError):
                    plan_command(
                        intent,
                        confirmed_state=self._golden_state(power=True, mode=HvacMode.HEAT),
                        capabilities=minimal_caps,
                        beep=False,
                    )

    def test_plan_command_validates_post_coalesce_state_and_carries_aux_heat_on_implicit_power_on(
        self,
    ) -> None:
        caps = decode_capabilities("0,83,228,46,0,0")

        # Implicit power-on into confirmed Heat with aux_heat=True via target_temperature
        planned_temp = plan_command(
            CommandIntent(target_temperature=24),
            confirmed_state=self._golden_state(
                power=False, mode=HvacMode.HEAT, aux_heat=True
            ),
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(
            planned_temp.frame.hex(),
            "a00c03b3000118800001306c010101",
        )
        self.assertEqual(planned_temp.expected.power, True)
        self.assertEqual(planned_temp.expected.aux_heat, True)

        # Valid coalesced transitions from incompatible pre-coalesce state
        self.assertEqual(
            plan_command(
                CommandIntent(power=True, fan=FanMode.HIGH),
                confirmed_state=self._golden_state(power=False, mode=HvacMode.COOL),
                capabilities=caps,
            ).expected.fan,
            FanMode.HIGH,
        )
        self.assertEqual(
            plan_command(
                CommandIntent(mode=HvacMode.HEAT, aux_heat=True),
                confirmed_state=self._golden_state(power=False, mode=HvacMode.COOL),
                capabilities=caps,
            ).expected.aux_heat,
            True,
        )
        self.assertEqual(
            plan_command(
                CommandIntent(mode=HvacMode.COOL, preset=PresetMode.BOOST),
                confirmed_state=self._golden_state(power=False, mode=HvacMode.FAN_ONLY),
                capabilities=caps,
            ).expected.preset,
            PresetMode.BOOST,
        )
        self.assertEqual(
            plan_command(
                CommandIntent(mode=HvacMode.COOL, preset=PresetMode.SLEEP),
                confirmed_state=self._golden_state(power=True, mode=HvacMode.FAN_ONLY),
                capabilities=caps,
            ).expected.preset,
            PresetMode.SLEEP,
        )

        # Invalid post-coalesce combinations
        for state, intent in (
            (
                self._golden_state(power=True, mode=HvacMode.HEAT),
                CommandIntent(power=False, aux_heat=True),
            ),
            (
                self._golden_state(power=True, mode=HvacMode.COOL),
                CommandIntent(mode=HvacMode.FAN_ONLY, preset=PresetMode.SLEEP),
            ),
            (
                self._golden_state(power=True, mode=HvacMode.COOL),
                CommandIntent(mode=HvacMode.DRY, preset=PresetMode.BOOST),
            ),
            (
                self._golden_state(power=True, mode=HvacMode.COOL),
                CommandIntent(mode=HvacMode.FAN_ONLY, target_temperature=24),
            ),
            (
                self._golden_state(power=True, mode=HvacMode.HEAT),
                CommandIntent(mode=HvacMode.COOL, aux_heat=True),
            ),
        ):
            with self.subTest(intent=intent):
                with self.assertRaises(ProtocolError):
                    plan_command(
                        intent,
                        confirmed_state=state,
                        capabilities=caps,
                    )

    def test_fan_only_while_confirmed_off_preserves_power_and_omits_run_status(
        self,
    ) -> None:
        caps = decode_capabilities("0,83,228,46,0,0")
        off_state = self._golden_state(power=False, mode=HvacMode.HEAT)

        planned_beep = plan_command(
            CommandIntent(fan=FanMode.LOW),
            confirmed_state=off_state,
            capabilities=caps,
            beep=True,
        )
        self.assertEqual(planned_beep.frame, bytes.fromhex("a00802a0000132d0000141"))
        self.assertEqual(
            planned_beep.expected,
            CommandIntent(power=False, fan=FanMode.LOW, aux_heat=False),
        )

        planned_silent = plan_command(
            CommandIntent(fan=FanMode.LOW),
            confirmed_state=off_state,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(planned_silent.frame, bytes.fromhex("a00401a0000132"))
        self.assertEqual(
            planned_silent.expected,
            CommandIntent(power=False, fan=FanMode.LOW, aux_heat=False),
        )

        self.assertEqual(
            encode_command(
                CommandIntent(fan=FanMode.LOW),
                confirmed_power=False,
                beep=True,
            ),
            bytes.fromhex("a00802a0000132d0000141"),
        )

    def test_merged_resolves_power_off_and_active_feature_conflicts_deterministically(
        self,
    ) -> None:
        caps = decode_capabilities("0,83,228,46,0,0")
        on_heat = self._golden_state(power=True, mode=HvacMode.HEAT)

        # Explicit power-off supersedes earlier active nanoeX or Auxiliary Heat
        off_after_nanoe = CommandIntent(nanoe=True).merged(power=False)
        self.assertEqual(off_after_nanoe, CommandIntent(power=False))
        self.assertEqual(
            plan_command(off_after_nanoe, confirmed_state=on_heat, capabilities=caps)
            .expected.power,
            False,
        )

        off_after_aux = CommandIntent(aux_heat=True).merged(power=False)
        self.assertEqual(off_after_aux, CommandIntent(power=False))
        self.assertEqual(
            plan_command(off_after_aux, confirmed_state=on_heat, capabilities=caps)
            .expected.power,
            False,
        )

        # Active nanoeX supersedes earlier power-off
        nanoe_after_off = CommandIntent(power=False).merged(nanoe=True)
        self.assertEqual(nanoe_after_off, CommandIntent(nanoe=True))
        planned_nanoe = plan_command(
            nanoe_after_off, confirmed_state=on_heat, capabilities=caps
        )
        self.assertEqual(planned_nanoe.expected.power, True)
        self.assertEqual(planned_nanoe.expected.nanoe, True)

        # Auxiliary Heat after power-off remains invalid post-coalesce
        aux_after_off = CommandIntent(power=False).merged(aux_heat=True)
        self.assertEqual(aux_after_off, CommandIntent(power=False, aux_heat=True))
        with self.assertRaises(ProtocolError):
            plan_command(aux_after_off, confirmed_state=on_heat, capabilities=caps)

        # Merging another CommandIntent directly matches field-wise merging
        combined = CommandIntent(mode=HvacMode.COOL, target_temperature=23).merged(
            CommandIntent(fan=FanMode.QUIET, illumination=False)
        )
        self.assertEqual(
            combined,
            CommandIntent(
                mode=HvacMode.COOL,
                target_temperature=23,
                fan=FanMode.QUIET,
                illumination=False,
            ),
        )

    def test_plan_command_eliminates_split_brain_for_coalesced_compounds(self) -> None:
        caps = decode_capabilities("0,83,228,46,0,0")

        # 1. turn_on + nanoeX in confirmed OFF Cool: frame has B000=42, C401=00; expected matches
        off_cool = self._golden_state(power=False, mode=HvacMode.COOL)
        planned_turn_on_nanoe = plan_command(
            CommandIntent(power=True, nanoe=True),
            confirmed_state=off_cool,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(
            planned_turn_on_nanoe.frame.hex(),
            "a0110480000130b0000142f201022000c4010100",
        )
        self.assertEqual(planned_turn_on_nanoe.expected.power, True)
        self.assertEqual(planned_turn_on_nanoe.expected.mode, HvacMode.COOL)
        self.assertEqual(planned_turn_on_nanoe.expected.nanoe, True)
        self.assertEqual(planned_turn_on_nanoe.expected.alone_nanoe, False)

        # 2. Sleep + mode + target_temperature: frame encodes B000, B300, 6C01, C401
        on_cool = self._golden_state(power=True, mode=HvacMode.COOL, aux_heat=False)
        planned_sleep_compound = plan_command(
            CommandIntent(
                mode=HvacMode.HEAT,
                target_temperature=22,
                preset=PresetMode.SLEEP,
            ),
            confirmed_state=on_cool,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(
            planned_sleep_compound.frame.hex(),
            "a0280a"
            "6d0101016f0101006e010100a000013180000130c1010101"
            "b00001436c010100c4010100b3000116",
        )
        self.assertEqual(planned_sleep_compound.expected.mode, HvacMode.HEAT)
        self.assertEqual(planned_sleep_compound.expected.target_temperature, 22)
        self.assertEqual(planned_sleep_compound.expected.fan, FanMode.QUIET)
        self.assertEqual(planned_sleep_compound.expected.illumination, False)
        self.assertEqual(planned_sleep_compound.expected.preset, PresetMode.SLEEP)
        self.assertEqual(planned_sleep_compound.expected.aux_heat, False)

        # 3. Boost + fan speed & Moist Cool + fan speed: frame encodes A000
        planned_boost_fan = plan_command(
            CommandIntent(preset=PresetMode.BOOST, fan=FanMode.HIGH),
            confirmed_state=on_cool,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(
            planned_boost_fan.frame.hex(),
            "a02409"
            "b0000142b30001136c010100c4010100"
            "6f0101016e0101006d01010080000130a0000136",
        )
        self.assertEqual(planned_boost_fan.expected.preset, PresetMode.BOOST)
        self.assertEqual(planned_boost_fan.expected.fan, FanMode.HIGH)

        planned_moist_fan = plan_command(
            CommandIntent(preset=PresetMode.MOIST_COOL, fan=FanMode.LOW),
            confirmed_state=on_cool,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(
            planned_moist_fan.frame.hex(),
            "a02409"
            "80000130b00001426e0101016f010100"
            "6d010100c4010100b30001136c010100a0000132",
        )
        self.assertEqual(planned_moist_fan.expected.preset, PresetMode.MOIST_COOL)
        self.assertEqual(planned_moist_fan.expected.fan, FanMode.LOW)

    def test_plan_command_keeps_expected_consistent_for_mixed_power_sleep_and_nanoe(
        self,
    ) -> None:
        caps = decode_capabilities("0,83,228,46,0,0")
        off_heat = self._golden_state(power=False, mode=HvacMode.HEAT)

        # Active mode + power-preserving vane from OFF -> expected.power is True
        planned_mode_vane = plan_command(
            CommandIntent(mode=HvacMode.COOL, vertical_vane=VanePosition.AUTO),
            confirmed_state=off_heat,
            capabilities=caps,
        )
        self.assertEqual(planned_mode_vane.expected.power, True)

        # turn_on + nanoe + aux_heat from OFF Heat -> valid Heat mode, not FAN_ONLY
        planned_on_nanoe_aux = plan_command(
            CommandIntent(power=True, nanoe=True, aux_heat=True),
            confirmed_state=off_heat,
            capabilities=caps,
        )
        self.assertEqual(planned_on_nanoe_aux.expected.mode, HvacMode.HEAT)
        self.assertEqual(planned_on_nanoe_aux.expected.aux_heat, True)

        # Sleep + illumination=True -> expected.illumination stays True matching 0xC101=00
        on_cool = self._golden_state(power=True, mode=HvacMode.COOL)
        planned_sleep_lit = plan_command(
            CommandIntent(preset=PresetMode.SLEEP, illumination=True),
            confirmed_state=on_cool,
            capabilities=caps,
        )
        self.assertEqual(planned_sleep_lit.expected.illumination, True)
        self.assertIn(bytes.fromhex("c1010100"), planned_sleep_lit.frame)

    def test_matches_allows_omitted_optional_epcs_while_rejecting_present_mismatch(
        self,
    ) -> None:
        base_payload = bytes.fromhex(
            "80000130a0000141b0000143b30001150d010143f4010141"
        )
        omitted_state = decode_confirmed_state(
            b"\xa1" + bytes((len(base_payload), 6)) + base_payload
        )
        expected = CommandIntent(
            power=True,
            mode=HvacMode.HEAT,
            target_temperature=21,
            aux_heat=True,
            illumination=True,
        )

        self.assertFalse(expected.matches(omitted_state))
        self.assertTrue(
            expected.matches(
                omitted_state, allow_omitted_epcs=frozenset({0x6C01, 0xC101})
            )
        )

        mismatch_payload = base_payload + bytes.fromhex("6c010100")
        mismatch_state = decode_confirmed_state(
            b"\xa1" + bytes((len(mismatch_payload), 7)) + mismatch_payload
        )
        self.assertFalse(
            expected.matches(
                mismatch_state, allow_omitted_epcs=frozenset({0x6C01, 0xC101})
            )
        )

    def test_plan_command_declares_readback_epcs_only_for_explicit_6c01_or_c101_writes(
        self,
    ) -> None:
        caps = decode_capabilities("0,83,228,46,0,0")
        on_heat = self._golden_state(power=True, mode=HvacMode.HEAT)
        on_cool = self._golden_state(power=True, mode=HvacMode.COOL)

        # Normal Heat temperature / fan / vane / nanoeX / mode / power do not target 0x6C01/0xC101
        for intent in (
            CommandIntent(target_temperature=21),
            CommandIntent(fan=FanMode.HIGH),
            CommandIntent(vertical_vane=VanePosition.AUTO),
            CommandIntent(nanoe=False),
            CommandIntent(power=False),
        ):
            planned = plan_command(intent, confirmed_state=on_heat, capabilities=caps)
            self.assertEqual(planned.readback_epcs, frozenset())

        # Explicit 0x6C01 / 0xC101 modifiers
        self.assertEqual(
            plan_command(
                CommandIntent(aux_heat=True), confirmed_state=on_heat, capabilities=caps
            ).readback_epcs,
            frozenset({0x6C01}),
        )
        self.assertEqual(
            plan_command(
                CommandIntent(illumination=False),
                confirmed_state=on_heat,
                capabilities=caps,
            ).readback_epcs,
            frozenset({0xC101}),
        )
        self.assertEqual(
            plan_command(
                CommandIntent(preset=PresetMode.SLEEP),
                confirmed_state=on_cool,
                capabilities=caps,
            ).readback_epcs,
            frozenset({0xC101}),
        )
        self.assertEqual(
            plan_command(
                CommandIntent(preset=PresetMode.BOOST),
                confirmed_state=on_heat,
                capabilities=caps,
            ).readback_epcs,
            frozenset({0x6C01}),
        )
        self.assertEqual(
            plan_command(
                CommandIntent(preset=PresetMode.MOIST_COOL),
                confirmed_state=on_cool,
                capabilities=caps,
            ).readback_epcs,
            frozenset({0x6C01}),
        )

    def test_command_intent_describe_mismatches_reports_differing_fields(self) -> None:
        state = self._golden_state(power=True, mode=HvacMode.HEAT)
        mismatches = CommandIntent(
            power=False,
            mode=HvacMode.COOL,
            illumination=False,
        ).describe_mismatches(state)

        self.assertEqual(
            mismatches,
            [
                "power (expected=False, got=True)",
                "mode (expected=cool, got=heat)",
                "illumination (expected=False, got=True)",
            ],
        )
        self.assertEqual(
            CommandIntent(power=True, mode=HvacMode.HEAT).describe_mismatches(state),
            [],
        )

    def test_moist_cool_to_heat_clears_6e01_and_expects_none(self) -> None:
        caps = decode_capabilities("0,83,228,46,0,0")
        moist_cool_state = replace(
            self._golden_state(power=True, mode=HvacMode.COOL, aux_heat=False),
            moist_cool=True,
        )
        planned = plan_command(
            CommandIntent(mode=HvacMode.HEAT),
            confirmed_state=moist_cool_state,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(
            planned.frame.hex(),
            "a01806b300011380000130b00001436c0101006e010100c4010100",
        )
        self.assertEqual(planned.expected.mode, HvacMode.HEAT)
        self.assertEqual(planned.expected.preset, PresetMode.NONE)

    def test_self_clean_encoding_decoding_and_capability_gating(self) -> None:
        caps = decode_capabilities("0,83,228,46,0,0")
        unsupported_caps = decode_capabilities("0,83,224,46,0,0")
        on_state = self._golden_state(power=True, mode=HvacMode.HEAT, aux_heat=False)

        start_beep = plan_command(
            CommandIntent(self_clean=True),
            confirmed_state=on_state,
            capabilities=caps,
            beep=True,
        )
        self.assertEqual(start_beep.frame.hex(), "a00a02120103000001d0000141")
        self.assertEqual(start_beep.expected.power, False)
        self.assertEqual(start_beep.expected.self_clean, True)

        start_silent = plan_command(
            CommandIntent(self_clean=True),
            confirmed_state=on_state,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(start_silent.frame.hex(), "a00601120103000001")

        active_frame = bytes.fromhex(
            "a15411"
            "80000131"
            "84000a2a00000b010000000000"
            "88000142"
            "a0000134"
            "b0000143"
            "b3000116"
            "0d010141"
            "120103000001"
            "6d010100"
            "6e010100"
            "6f010100"
            "c0010100"
            "c4010100"
            "c80103000168"
            "c90103000168"
            "f201022000"
            "f4010144"
        )
        active_state = decode_confirmed_state(active_frame)
        self.assertFalse(active_state.power)
        self.assertTrue(active_state.self_clean)

        omitted_1201_frame = bytes.fromhex(
            "a14e10"
            "80000131"
            "84000a2a00000b010000000000"
            "88000142"
            "a0000136"
            "b0000143"
            "b3000116"
            "0d010141"
            "6d010100"
            "6e010100"
            "6f010100"
            "c0010100"
            "c4010100"
            "c80103000168"
            "c90103000168"
            "f201022000"
            "f4010143"
        )
        retained = decode_confirmed_state(omitted_1201_frame).with_retained_optional_state(
            active_state
        )
        self.assertTrue(retained.self_clean)

        stop_beep = plan_command(
            CommandIntent(self_clean=False),
            confirmed_state=active_state,
            capabilities=caps,
            beep=True,
        )
        self.assertEqual(stop_beep.frame.hex(), "a00a02120103000000d0000141")
        self.assertEqual(stop_beep.expected.power, False)
        self.assertEqual(stop_beep.expected.self_clean, False)

        stop_silent = plan_command(
            CommandIntent(self_clean=False),
            confirmed_state=active_state,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(stop_silent.frame.hex(), "a00601120103000000")

        resume_heat = plan_command(
            CommandIntent(target_temperature=23),
            confirmed_state=active_state.with_retained_optional_state(on_state),
            capabilities=caps,
            beep=True,
        )
        self.assertEqual(resume_heat.expected.power, True)
        self.assertEqual(resume_heat.expected.self_clean, False)

        with self.assertRaises(ProtocolError):
            plan_command(
                CommandIntent(self_clean=True),
                confirmed_state=on_state,
                capabilities=unsupported_caps,
                beep=True,
            )

    def test_relative_timer_encoding_decoding_and_capability_gating(self) -> None:
        caps = decode_capabilities("0,83,228,46,0,0")
        unsupported_caps = decode_capabilities("0,83,228,44,0,0")
        self.assertTrue(caps.supports_relative_timer)
        self.assertFalse(unsupported_caps.supports_relative_timer)

        base_frame = bytes.fromhex(
            "a17715"
            "8000013084000a2a00000b01000000000088000142a0000141b0000143"
            "b30001130d0101431201030000006b0101006c0101006d0101006e010100"
            "6f0101007f011443532d3234000053e42e0000000a000000000000c0010100"
            "c1010100c4010100c80103000168c90103000168f201022000f4010141"
        )
        base_state = decode_confirmed_state(base_frame)
        self.assertFalse(base_state.timer_on_enabled)
        self.assertEqual(base_state.timer_on_minutes, 360)
        self.assertFalse(base_state.timer_off_enabled)
        self.assertEqual(base_state.timer_off_minutes, 360)

        enable_on_beep = plan_command(
            CommandIntent(timer_on_enabled=True),
            confirmed_state=base_state,
            capabilities=caps,
            beep=True,
        )
        self.assertEqual(enable_on_beep.frame.hex(), "a00a02c80103010168d0000141")
        self.assertIsNone(enable_on_beep.expected.power)
        self.assertEqual(enable_on_beep.expected.timer_on_enabled, True)
        self.assertEqual(enable_on_beep.expected.timer_on_minutes, 360)
        self.assertEqual(enable_on_beep.readback_epcs, frozenset({0xC801}))

        set_off_60_silent = plan_command(
            CommandIntent(timer_off_minutes=60),
            confirmed_state=base_state,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(set_off_60_silent.frame.hex(), "a00601c9010301003c")
        self.assertIsNone(set_off_60_silent.expected.power)
        self.assertEqual(set_off_60_silent.expected.timer_off_enabled, True)
        self.assertEqual(set_off_60_silent.expected.timer_off_minutes, 60)
        self.assertEqual(set_off_60_silent.readback_epcs, frozenset({0xC901}))

        enabled_frame = bytes.fromhex(
            "a17715"
            "8000013084000a2a00000b01000000000088000142a0000141b0000143"
            "b30001130d0101431201030000006b0101006c0101016d0101006e010100"
            "6f0101007f011443532d3234000053e42e0000000a000000000000c0010100"
            "c1010100c4010100c8010301003cc90103010001f201022000f4010141"
        )
        enabled_state = decode_confirmed_state(enabled_frame)
        self.assertTrue(enabled_state.timer_on_enabled)
        self.assertEqual(enabled_state.timer_on_minutes, 60)
        self.assertTrue(enabled_state.timer_off_enabled)
        self.assertEqual(enabled_state.timer_off_minutes, 1)

        disable_off_beep = plan_command(
            CommandIntent(timer_off_enabled=False),
            confirmed_state=enabled_state,
            capabilities=caps,
            beep=True,
        )
        self.assertEqual(disable_off_beep.frame.hex(), "a00a02c90103000001d0000141")
        self.assertEqual(disable_off_beep.expected.timer_off_enabled, False)
        self.assertIsNone(disable_off_beep.expected.timer_off_minutes)
        # Hardware preserves its stored minutes even if the disable write had different bytes
        retained_after_disable = enabled_frame.replace(
            bytes.fromhex("c90103010001"), bytes.fromhex("c90103000168")
        )
        self.assertTrue(
            disable_off_beep.expected.matches(
                decode_confirmed_state(retained_after_disable)
            )
        )

        # Sparse A1 omitting 0xC801/0xC901 retains prior timer state
        omitted_payload = bytes.fromhex(
            "80000130b0000143b3000113a0000141f40101410d010143"
            "6f0101006e0101006d010100"
        )
        omitted = bytes((0xA1, len(omitted_payload), 9)) + omitted_payload
        retained = decode_confirmed_state(omitted).with_retained_optional_state(
            enabled_state
        )
        self.assertTrue(retained.timer_on_enabled)
        self.assertEqual(retained.timer_on_minutes, 60)
        self.assertTrue(retained.timer_off_enabled)
        self.assertEqual(retained.timer_off_minutes, 1)

        # Malformed length
        bad_timer = enabled_frame.replace(
            bytes.fromhex("c8010301003c"), bytes.fromhex("c80102013c")
        )
        bad_timer = bytes((0xA1, bad_timer[1] - 1, bad_timer[2])) + bad_timer[3:]
        with self.assertRaises(MalformedFrameError):
            decode_confirmed_state(bad_timer)

        # Validation & capability errors
        for invalid_intent in (
            CommandIntent(timer_on_minutes=0),
            CommandIntent(timer_on_minutes=1441),
            CommandIntent(timer_on_minutes=15.5),
            CommandIntent(timer_on_minutes=True),
            CommandIntent(timer_off_enabled=False, timer_off_minutes=30),
        ):
            with self.assertRaises(ProtocolError):
                plan_command(
                    invalid_intent,
                    confirmed_state=base_state,
                    capabilities=caps,
                    beep=True,
                )

        with self.assertRaises(ProtocolError):
            plan_command(
                CommandIntent(timer_on_enabled=True),
                confirmed_state=base_state,
                capabilities=unsupported_caps,
                beep=True,
            )

    def test_explicit_aux_heat_intent_allows_heat_transitions_when_confirmed_aux_heat_is_none(
        self,
    ) -> None:
        caps = decode_capabilities(b"0,83,228,46,0,0")
        omitted_off_heat = bytes.fromhex(
            "a14e108000013184000a2a00000b01000000000088000142a0000141b0000143"
            "b30001130d0101436d0101006e0101006f010100c0010100c4010100c80103000168"
            "c90103000168f201022000f4010141"
        )
        off_heat_state = decode_confirmed_state(omitted_off_heat)
        self.assertIsNone(off_heat_state.aux_heat)

        with self.assertRaises(ProtocolError):
            plan_command(
                CommandIntent(power=True),
                confirmed_state=off_heat_state,
                capabilities=caps,
                beep=False,
            )
        with self.assertRaises(ProtocolError):
            plan_command(
                CommandIntent(power=True, preset=PresetMode.NONE),
                confirmed_state=off_heat_state,
                capabilities=caps,
                beep=False,
            )

        power_on_silent = plan_command(
            CommandIntent(power=True, aux_heat=False),
            confirmed_state=off_heat_state,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(power_on_silent.frame.hex(), "a00802800001306c010100")
        self.assertIs(power_on_silent.expected.power, True)
        self.assertIs(power_on_silent.expected.aux_heat, False)
        self.assertEqual(power_on_silent.readback_epcs, frozenset({0x6C01}))

        power_on_beep = plan_command(
            CommandIntent(power=True, aux_heat=False),
            confirmed_state=off_heat_state,
            capabilities=caps,
            beep=True,
        )
        self.assertEqual(power_on_beep.frame.hex(), "a00c03800001306c010100d0000141")

        power_on_aux_on_silent = plan_command(
            CommandIntent(power=True, aux_heat=True),
            confirmed_state=off_heat_state,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(power_on_aux_on_silent.frame.hex(), "a00802800001306c010101")
        power_on_none_aux_off = plan_command(
            CommandIntent(power=True, preset=PresetMode.NONE, aux_heat=False),
            confirmed_state=off_heat_state,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(
            power_on_none_aux_off.frame.hex(),
            "a014056f0101006e0101006d010100800001306c010100",
        )

        omitted_on_cool = omitted_off_heat.replace(
            bytes.fromhex("80000131"), bytes.fromhex("80000130")
        ).replace(bytes.fromhex("b0000143"), bytes.fromhex("b0000142"))
        on_cool_state = decode_confirmed_state(omitted_on_cool)
        to_heat_silent = plan_command(
            CommandIntent(mode=HvacMode.HEAT, aux_heat=False),
            confirmed_state=on_cool_state,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(
            to_heat_silent.frame.hex(),
            "a01405b300011380000130b00001436c010100c4010100",
        )
        self.assertIs(to_heat_silent.expected.aux_heat, False)
        self.assertEqual(to_heat_silent.readback_epcs, frozenset({0x6C01}))
        to_heat_beep = plan_command(
            CommandIntent(mode=HvacMode.HEAT, aux_heat=True),
            confirmed_state=on_cool_state,
            capabilities=caps,
            beep=True,
        )
        self.assertEqual(
            to_heat_beep.frame.hex(),
            "a01806b300011380000130b00001436c010101c4010100d0000141",
        )

        to_sleep_heat_silent = plan_command(
            CommandIntent(
                mode=HvacMode.HEAT,
                preset=PresetMode.SLEEP,
                aux_heat=False,
            ),
            confirmed_state=on_cool_state,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(
            to_sleep_heat_silent.frame.hex(),
            "a0280a6d0101016f0101006e010100a000013180000130c1010101b00001436c010100c4010100b3000113",
        )
        self.assertIs(to_sleep_heat_silent.expected.aux_heat, False)
        self.assertEqual(
            to_sleep_heat_silent.readback_epcs, frozenset({0x6C01, 0xC101})
        )
        to_sleep_heat_beep = plan_command(
            CommandIntent(
                mode=HvacMode.HEAT,
                preset=PresetMode.SLEEP,
                aux_heat=True,
            ),
            confirmed_state=on_cool_state,
            capabilities=caps,
            beep=True,
        )
        self.assertEqual(
            to_sleep_heat_beep.frame.hex(),
            "a02c0b6d0101016f0101006e010100a000013180000130c1010101b00001436c010101c4010100b3000113d0000141",
        )

    def test_optional_switch_state_and_with_restored_optional_state(self) -> None:
        omitted_on = decode_confirmed_state(
            bytes.fromhex(
                "a14e108000013084000a2a00000b01000000000088000142a0000141b0000143"
                "b30001130d0101436d0101006e0101006f010100c0010100c4010100c80103000168"
                "c90103000168f201022000f4010141"
            )
        )
        # Inferred power=True does NOT synthesize self_clean=False in persistence
        self.assertEqual(
            OptionalSwitchState.from_confirmed_state(omitted_on),
            OptionalSwitchState(illumination=None, aux_heat=None, self_clean=None),
        )
        self.assertIsNone(OptionalSwitchState.from_dict(["bad"]))
        self.assertIsNone(OptionalSwitchState.from_dict({"self_clean": True}))
        parsed = OptionalSwitchState.from_dict(
            {"illumination": True, "aux_heat": False, "self_clean": False}
        )
        self.assertEqual(
            parsed,
            OptionalSwitchState(illumination=True, aux_heat=False, self_clean=False),
        )

        # Restored values populate omitted EPCs without synthesizing raw properties
        seeded = omitted_on.with_restored_optional_state(parsed)
        self.assertIs(seeded.illumination, True)
        self.assertIs(seeded.aux_heat, False)
        self.assertIs(seeded.self_clean, False)
        self.assertNotIn(0xC101, seeded.properties)
        self.assertNotIn(0x6C01, seeded.properties)
        self.assertNotIn(0x1201, seeded.properties)

        # Present EPCs (even an unmapped byte decoding to None) are never overridden
        present_unmapped_c101 = decode_confirmed_state(
            bytes.fromhex(
                "a152118000013084000a2a00000b01000000000088000142a0000141b0000143"
                "b30001130d0101436d0101006e0101006f010100c0010100c1010102c4010100"
                "c80103000168c90103000168f201022000f4010141"
            )
        )
        self.assertIn(0xC101, present_unmapped_c101.properties)
        self.assertIsNone(present_unmapped_c101.illumination)
        not_overridden = present_unmapped_c101.with_restored_optional_state(parsed)
        self.assertIsNone(not_overridden.illumination)
        self.assertIs(not_overridden.aux_heat, False)
        self.assertIs(not_overridden.self_clean, False)


class CsEj27Fs10nTests(unittest.TestCase):
    def test_decodes_cs_ej27fs10n_capabilities_and_vane_choices(self) -> None:
        capabilities = decode_capabilities("32,18,8,6,0,0")

        self.assertEqual(capabilities.values, (32, 18, 8, 6, 0, 0))
        self.assertEqual(capabilities.temperature_step, 1.0)
        self.assertTrue(capabilities.long_fan_scale)
        self.assertTrue(capabilities.has_vertical_vane_positions)
        self.assertTrue(capabilities.has_horizontal_vane_positions)
        self.assertTrue(capabilities.supports_nanoe)
        self.assertFalse(capabilities.supports_moist_cool)
        self.assertFalse(capabilities.supports_powerful)
        self.assertFalse(capabilities.supports_sleep)
        self.assertFalse(capabilities.supports_self_clean)
        self.assertTrue(capabilities.supports_internal_drying)
        self.assertTrue(capabilities.supports_dry_or_clean)
        self.assertFalse(capabilities.supports_illumination)
        self.assertFalse(capabilities.supports_sterilization)
        self.assertTrue(capabilities.supports_aux_heat)
        self.assertTrue(capabilities.supports_relative_timer)
        self.assertFalse(capabilities.supports_fresh_air)
        self.assertEqual(
            capabilities.vertical_vane_modes,
            (
                VanePosition.AUTO,
                VanePosition.POS_1,
                VanePosition.POS_2,
                VanePosition.POS_3,
                VanePosition.POS_4,
                VanePosition.POS_5,
            ),
        )
        self.assertEqual(
            capabilities.horizontal_vane_modes,
            (
                VanePosition.AUTO,
                VanePosition.CENTER,
                VanePosition.FAR_LEFT,
                VanePosition.MID_LEFT,
                VanePosition.MID_RIGHT,
                VanePosition.FAR_RIGHT,
            ),
        )

    def test_cs_ej27fs10n_rejects_unsupported_vanes_and_allows_internal_drying(
        self,
    ) -> None:
        caps = decode_capabilities("32,18,8,6,0,0")
        state = decode_confirmed_state(
            bytes.fromhex(
                "a177158000013084000a2a00000b01000000000088000142a0000136b0000143"
                "b300011e0d0101401201030000006b0101006c0101016d0101006e010100"
                "6f0101007f011443532d3233012012080600000007000000000000c0010100"
                "c1010100c4010100c80103000168c90103000168f201022000f4010146"
            )
        )

        self.assertEqual(state.mode, HvacMode.HEAT)
        self.assertEqual(state.target_temperature, 30.0)
        self.assertEqual(state.fan, FanMode.HIGH)
        self.assertEqual(state.vertical_vane, VanePosition.AUTO)
        self.assertEqual(state.horizontal_vane, VanePosition.AUTO)
        self.assertFalse(state.self_clean)
        self.assertEqual(state.unknown_properties, {})

        for unsupported_vv in (VanePosition.SWING, VanePosition.STOP):
            with self.subTest(vertical_vane=unsupported_vv):
                with self.assertRaises(ProtocolError):
                    plan_command(
                        CommandIntent(vertical_vane=unsupported_vv),
                        confirmed_state=state,
                        capabilities=caps,
                    )

        for unsupported_hv in (
            VanePosition.SWING,
            VanePosition.WIDE,
            VanePosition.STOP,
        ):
            with self.subTest(horizontal_vane=unsupported_hv):
                with self.assertRaises(ProtocolError):
                    plan_command(
                        CommandIntent(horizontal_vane=unsupported_hv),
                        confirmed_state=state,
                        capabilities=caps,
                    )

        vv_pos3 = plan_command(
            CommandIntent(vertical_vane=VanePosition.POS_3),
            confirmed_state=state,
            capabilities=caps,
            beep=True,
        )
        self.assertEqual(vv_pos3.frame.hex(), "a00802f4010143d0000141")

        hv_mid_left = plan_command(
            CommandIntent(horizontal_vane=VanePosition.MID_LEFT),
            confirmed_state=state,
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(hv_mid_left.frame.hex(), "a004010d01016c")

        dry_on_beep = plan_command(
            CommandIntent(self_clean=True),
            confirmed_state=state,
            capabilities=caps,
            beep=True,
        )
        self.assertEqual(dry_on_beep.frame.hex(), "a00a02120103000001d0000141")
        self.assertEqual(dry_on_beep.expected.power, False)
        self.assertEqual(dry_on_beep.expected.self_clean, True)

        dry_off_silent = plan_command(
            CommandIntent(self_clean=False),
            confirmed_state=replace(state, power=False, self_clean=True),
            capabilities=caps,
            beep=False,
        )
        self.assertEqual(dry_off_silent.frame.hex(), "a00601120103000000")


if __name__ == "__main__":
    unittest.main()
