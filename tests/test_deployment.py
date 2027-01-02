import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


REPOSITORY = Path(__file__).resolve().parents[1]
SCRIPT = REPOSITORY / "scripts" / "deploy-to-home-assistant.sh"


class DeploymentScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "commands.log"
        for command in ("ssh", "scp"):
            path = self.bin / command
            path.write_text(
                textwrap.dedent(
                    f"""\
                    #!/bin/sh
                    printf '%s %s\\n' '{command}' "$*" >> "$PAPAGZ_DEPLOY_TEST_LOG"
                    """
                )
            )
            path.chmod(0o755)

    def run_script(
        self,
        env_content: str | None,
        *,
        inherited: dict[str, str] | None = None,
        args: tuple[str, ...] = (),
    ) -> subprocess.CompletedProcess[str]:
        env_file = self.root / "local.env"
        if env_content is not None:
            env_file.write_text(env_content)
        env = os.environ.copy()
        env.update({
            "PATH": f"{self.bin}:{env['PATH']}",
            "PAPAGZ_DEPLOY_ENV_FILE": str(env_file),
            "PAPAGZ_DEPLOY_TEST_LOG": str(self.log),
        })
        if inherited:
            env.update(inherited)
        return subprocess.run(
            [str(SCRIPT), *args],
            cwd=self.root,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

    def assert_no_transport_calls(self) -> None:
        self.assertFalse(self.log.exists(), "SSH or scp ran despite an unsafe config")

    def test_missing_local_environment_fails_without_fallback_host(self) -> None:
        result = self.run_script(None)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PAPAGZ deployment environment file is missing", result.stderr)
        self.assert_no_transport_calls()

    def test_missing_required_value_ignores_inherited_fallback(self) -> None:
        result = self.run_script(
            "HA_USER=ha\nHA_CONFIG_DIR=/config\n",
            inherited={"HA_HOST": "unintended.example", "HA_USER": "root"},
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("HA_HOST is required", result.stderr)
        self.assert_no_transport_calls()

    def test_unsafe_host_or_config_path_fails_before_ssh_or_scp(self) -> None:
        for replacement in ("HA_HOST='ha local'", "HA_CONFIG_DIR=/"):
            with self.subTest(replacement=replacement):
                content = (
                    "HA_HOST=ha.local\nHA_USER=ha\nHA_CONFIG_DIR=/config\n"
                ).replace(
                    next(line for line in (
                        "HA_HOST=ha.local",
                        "HA_CONFIG_DIR=/config",
                    ) if replacement.startswith(line.split("=", 1)[0])),
                    replacement,
                )
                result = self.run_script(content)

                self.assertNotEqual(result.returncode, 0)
                self.assertIn("is unsafe", result.stderr)
                self.assert_no_transport_calls()

    def test_deploys_only_integration_to_configured_custom_components(self) -> None:
        result = self.run_script(
            "HA_HOST=ha-private.local\n"
            "HA_USER=homeassistant\n"
            "HA_CONFIG_DIR=/srv/home-assistant\n"
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.log.read_text().splitlines()
        self.assertEqual(len(calls), 4)
        self.assertIn("ssh ", calls[0])
        self.assertIn("BatchMode=yes", calls[0])
        self.assertIn("homeassistant@ha-private.local", calls[0])
        self.assertIn("/srv/home-assistant/custom_components", calls[0])
        self.assertIn("scp ", calls[1])
        self.assertIn(
            f"{REPOSITORY}/custom_components/panasonic_papagz_ble/.",
            calls[1],
        )
        self.assertIn(
            "homeassistant@ha-private.local:/srv/home-assistant/custom_components/"
            ".panasonic_papagz_ble.staging/",
            calls[1],
        )
        self.assertNotIn(str(REPOSITORY) + "/tests", calls[1])
        self.assertIn("ssh ", calls[2])
        self.assertIn(
            "mv -- '/srv/home-assistant/custom_components/.panasonic_papagz_ble.staging' "
            "'/srv/home-assistant/custom_components/panasonic_papagz_ble'",
            calls[2],
        )
        self.assertIn("ssh ", calls[3])
        self.assertIn("ha core restart", calls[3])

    def test_no_restart_flag_skips_ha_restart(self) -> None:
        result = self.run_script(
            "HA_HOST=ha-private.local\n"
            "HA_USER=homeassistant\n"
            "HA_CONFIG_DIR=/srv/home-assistant\n",
            args=("--no-restart",),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.log.read_text().splitlines()
        self.assertEqual(len(calls), 3)
        self.assertFalse(any("ha core restart" in call for call in calls))


if __name__ == "__main__":
    unittest.main()
