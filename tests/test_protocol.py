import unittest

from custom_components.panasonic_papagz_ble.protocol import (
    FanMode,
    CommandIntent,
    PresetMode,
    HvacMode,
    MalformedFrameError,
    VanePosition,
    decode_capabilities,
    decode_confirmed_state,
    decode_identity,
    encode_command,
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

    def test_encodes_fan_with_confirmed_nanoex_state(self) -> None:
        for confirmed_nanoe, nanoe_raw in ((False, "0000"), (True, "2000")):
            with self.subTest(confirmed_nanoe=confirmed_nanoe):
                frame = encode_command(
                    CommandIntent(mode=HvacMode.FAN_ONLY),
                    confirmed_nanoe=confirmed_nanoe,
                    beep=False,
                )

                self.assertEqual(
                    frame.hex(),
                    f"a0110480000130b0000145f20102{nanoe_raw}c4010100",
                )

    def test_active_fan_marker_does_not_force_standalone_nanoex_off(self) -> None:
        frame = encode_command(
            CommandIntent(nanoe=False),
            confirmed_power=True,
            confirmed_mode=HvacMode.FAN_ONLY,
            confirmed_alone_nanoe=True,
            beep=True,
        )

        self.assertEqual(
            frame.hex(),
            "a0150580000130b0000145f201020000c4010100d0000141",
        )

    def test_standalone_nanoex_off_requires_confirmed_power_off(self) -> None:
        frame = encode_command(
            CommandIntent(nanoe=False),
            confirmed_power=False,
            confirmed_mode=HvacMode.FAN_ONLY,
            confirmed_alone_nanoe=True,
            beep=True,
        )

        self.assertEqual(
            frame.hex(),
            "a0150580000131b0000145f201022000c4010101d0000141",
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


if __name__ == "__main__":
    unittest.main()
