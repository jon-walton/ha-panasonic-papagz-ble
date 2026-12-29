# Panasonic PAPAGZ BLE for Home Assistant

[简体中文](README.zh-CN.md)

Local Bluetooth Low Energy control for supported mainland-China Panasonic air conditioners using the PAPAGZ protocol. The initially hardware-verified model is `CS-Y18KT10N`.

This repository is a HACS-compatible custom integration. The installable code is exclusively in `custom_components/panasonic_papagz_ble/`; development files, tests, and deployment tooling are not copied into Home Assistant.

## Status and safety

The integration discovers connectable advertisements named `PAPAGZ-CS*`, `PAPAGZ-CZ*`, or `PAPAGZ#*`, obtains the stable DevID over GATT, and exposes confirmed power, mode, and whole-degree target temperature. Identical models are shown with the final DevID identifier characters so users can select the intended unit. The initial release deliberately refuses capability sets with fractional temperature steps rather than scaling unverified writes or exposing misleading climate metadata. It does not expose a synthetic room temperature. Commands are confirmed by a matching `0xA1` indication and are never replayed automatically after a write attempt.

Automated tests use a fake GATT boundary and never access Bluetooth or a physical air conditioner. The standalone probe is read-only by default. A live write is a separate, explicitly guarded human workflow; no test, deployment command, or routine smoke test can invoke it implicitly.

GitHub Actions runs `./scripts/check`, Home Assistant's `hassfest`, and HACS validation on pushes and pull requests. Direct local deployment from a checkout remains supported for development.

## Installation

### HACS custom repository

1. In HACS, add `https://github.com/jon-walton/ha-panasonic-papagz-ble` as a custom **Integration** repository.
2. Install **Panasonic PAPAGZ BLE**.
3. Restart Home Assistant, then add **Panasonic PAPAGZ BLE** from **Settings → Devices & services** when its advertisement is visible.

Home Assistant installs custom integrations from the repository's `custom_components/` directory. HACS installation is HACS-managed; do not also sync the same integration with the checkout deployment script.

### Direct deployment from a source checkout

For private local iteration, clone the repository on the development Mac and configure only its gitignored local connection file:

```bash
cp .env.example .env
# Set every value in .env; keep passwords/tokens out of the file.
```

Verify that the selected `HA_HOST` and `HA_USER` already work with the Mac's SSH key or SSH config, without an interactive password prompt. Then deploy:

```bash
./scripts/deploy-to-home-assistant.sh
```

The script fails before SSH or rsync if `.env` is missing, a value is empty or unsafe, `ssh`/`rsync` is unavailable, or inherited environment variables might supply a fallback host. It uses noninteractive existing SSH authentication and synchronizes only `custom_components/panasonic_papagz_ble/` to the configured `custom_components` directory. `--delete` applies only inside that one integration destination.

See [Local development and deployment](docs/local-development.md) for the nearby-Mac/remote-Mac workflows, reload and restart rules, and the guarded live-probe workflow.

## Upgrades

- **Source checkout:** update or switch to the intended commit, rerun the deployment script, and follow the restart guidance below. This is the current private-development path and does not depend on a tag or release.
- **HACS checkout/custom repository install:** update through HACS and restart when HACS reports the files are replaced. Do not mix it with direct rsync deployment.
- **Future tagged release:** release archives are optional and are not currently automated. If tagged releases are later published, install/upgrade through HACS's release selection or copy only the `custom_components/panasonic_papagz_ble/` directory from the selected archive. A tag is never silently substituted when a source commit is explicitly deployed.

## Reload or restart after development changes

- **Full Home Assistant restart:** required after a first install, changing integration Python files, `manifest.json` requirements/dependencies, or Bluetooth metadata. Python custom-integration modules are not safely hot-replaced.
- **Integration entry reload:** sufficient after changing an options value supported by the options flow, because no Bluetooth call is needed for that edit. A per-entry **Reload** can also retry an already-loaded entry after a transient setup failure.
- **No HACS updater reload shortcut:** after HACS replaces code, use a full restart. Reloading an entity or automation is not a substitute for loading new custom-integration code.

## Development tests

Run the repository's complete offline gate at the public protocol, fake-GATT, deployment-script, and probe CLI seams:

```bash
./scripts/check
```

It verifies `uv.lock`, then runs all unit tests, Python compilation, JSON parsing, shell syntax checks, and `git diff --check`. The committed lockfile makes the optional `papagz-probe` tooling reproducible; Home Assistant still installs runtime requirements from the custom integration's `manifest.json`. The tests cover outgoing command bytes, config-flow behavior, Home Assistant climate behavior, transaction failures, script configuration safety, and probe write guards. They never contact real Bluetooth hardware.

## Recovering an unavailable air conditioner

Each configured air conditioner exposes a **Rescan BLE route** button on its Home Assistant device. Use it after changing the unit's Wi-Fi/Bluetooth mode or when radio contention has left the integration unavailable. The action performs fresh active Bluetooth discovery, opens short-lived read-only GATT sessions, and accepts a route only after its B1 DevID and A1 confirmed state match the existing config entry. It does not create another entry or change any air-conditioner setting.

Before pressing the button, close WeChat or any other single-client BLE session that may be connected to the air conditioner. The air conditioner's Wi-Fi-light state is only an indicator; toggling or observing that light is not itself a recovery command. A failed rescan leaves the prior address and confirmed state unchanged and reports the reason in Home Assistant.

## Live probe

Install the separate optional dependency and run the safe default read-only inspection:

```bash
python3 -m pip install -e '.[probe]'
papagz-probe
```

The read-only path discovers, connects, reads capability/identity/confirmed state, and disconnects. To perform a deliberately controlled reversible temperature test, follow the complete [live-probe workflow](docs/local-development.md#reversible-live-temperature-check). The probe records and guards both original temperature and power. A unit that started OFF requires a two-command, human-invoked restoration plan; a physical display disagreement is a stop point, not a cue to send another command.

## Protocol reference

The sanitized protocol, evidence labels, and exact captured golden frames are in [the protocol reference](docs/papagz-protocol-reference.md). Vendor JavaScript, temporary unpack paths, and machine-specific paths are not committed.
