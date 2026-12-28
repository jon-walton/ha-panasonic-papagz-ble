import unittest

from custom_components.panasonic_papagz_ble.protocol import (
    FanMode,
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
        self.assertFalse(state.fault_active)
        self.assertEqual(state.error_code, "0000")
        self.assertEqual(state.run_forbidden, 0)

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
        frame = encode_command(
            power=True,
            mode=HvacMode.HEAT,
            target_temperature=21,
            beep=True,
        )

        self.assertEqual(
            frame.hex(),
            "a0100480000130b0000143b3000115d0000141",
        )

    def test_encodes_exact_silent_compound_heat_temperature_frame(self) -> None:
        frame = encode_command(
            power=True,
            mode="heat",
            target_temperature=21,
            beep=False,
        )

        self.assertEqual(frame.hex(), "a00c0380000130b0000143b3000115")

    def test_encodes_exact_power_frames_with_beep(self) -> None:
        self.assertEqual(encode_command(power=True, beep=True).hex(), "a0080280000130d0000141")
        self.assertEqual(encode_command(power=False, beep=True).hex(), "a0080280000131d0000141")

    def test_encodes_mode_request_as_power_on_compound(self) -> None:
        self.assertEqual(
            encode_command(mode=HvacMode.COOL, beep=False).hex(),
            "a0080280000130b0000142",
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
