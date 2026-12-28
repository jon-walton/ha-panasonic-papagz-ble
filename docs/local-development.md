# Local development and deployment

## Deployment source of truth

The Home Assistant host receives only `custom_components/panasonic_papagz_ble/`. The repository, tests, `.env`, protocol documents, and scripts remain on the private development Mac.

```text
private checkout                              Home Assistant config
custom_components/panasonic_papagz_ble/  ->  <HA_CONFIG_DIR>/custom_components/
                                                                    panasonic_papagz_ble/
```

## Configure private SSH deployment

Copy the committed empty template and fill every value:

```bash
cp .env.example .env
```

```dotenv
HA_HOST=home-assistant-ssh-alias
HA_USER=existing-ssh-user
HA_CONFIG_DIR=/config
```

`.env` is gitignored. Do not put passwords, private keys, or long-lived tokens in it. Set up and test the host and user through the Mac's existing SSH keys and `~/.ssh/config` before deployment.

The deployment script deliberately has no default host, user, or config directory. It ignores inherited values for these three variables, validates the local file, and passes `BatchMode=yes` plus strict host-key checking to SSH. A missing key, unknown or changed host key, unreachable host, or bad permissions therefore fails; the script does not fall back to a committed address or prompt for a password.

Deploy from any working directory inside or outside the checkout:

```bash
/path/to/checkout/scripts/deploy-to-home-assistant.sh
```

The first SSH command creates only the configured custom-components parent. Rsync then synchronizes only the PAPAGZ integration with `--delete`; no repository-level or Home Assistant configuration files are transferred.

## Private Mac workflow: nearby and later remote

### Nearby development

While the Mac is near the Home Assistant Raspberry Pi, use a local SSH-config alias (for example an mDNS-backed alias) in `HA_HOST`. Pull the intended checkout commit, run the offline tests, deploy the integration, and fully restart Home Assistant when integration code or metadata changed. BLE probing from the Mac is useful only for nearby hardware inspection and is not part of the production integration's dependency path.

### Later remote access

The Mac may move elsewhere. Keep the same private checkout and `.env`, but set `HA_HOST` to an existing SSH alias that reaches the Pi through the user's approved private network or VPN arrangement. No public Home Assistant port, embedded password, or portable credential is added to the repository. The same checked command works; the integration continues to use the Pi's Home Assistant Bluetooth environment, not the Mac.

When the remote route is unavailable, deployment fails closed. Do not replace the validated host with an ad-hoc fallback address in the committed files.

## Home Assistant activation

After a deployment of code or `manifest.json`, restart Home Assistant. Then select **Settings → Devices & services**, add **Panasonic PAPAGZ BLE**, and choose the discovered unit. The config flow uses the DevID obtained from `0xB1`, not the platform BLE address, as the stable identity.

After a beep-option change, the entry can be reloaded in **Settings → Devices & services**; the options flow itself does not connect to Bluetooth. A reload is not sufficient after Python or manifest replacement because an already-running Home Assistant process retains the prior custom-integration code.

## Hardware-test preconditions

The initial hardware validation established that the PAPAGZ radio is a single-client surface. Before any live check:

1. Keep the intended unit physically observable and identify it by DevID, not by the macOS/CoreBluetooth transport UUID.
2. Close the WeChat mini program and avoid simultaneous Home Assistant, proxy, or other GATT clients. A competing client can make the unit disappear from discovery, refuse connection, or delay indications.
3. Run a read-only probe before every write session. Confirm identity, current power, mode, and target temperature, and do not proceed when a value differs from the human's observation.
4. Treat the flashing Wi-Fi configuration light as unrelated to the initial BLE-control success: after provisioning state is resolved, reads and writes were verified with that light off. If only one unit appears or connection attempts fail, first resolve current client/provisioning contention rather than inferring that the integration needs the flashing light.
5. Use one guarded write per invocation. Check the physical display and audible beep after it; a matching A1 is protocol confirmation, not a substitute for physical observation. On disagreement, stop without replay or automatic restoration.

## Reversible live temperature check

The live workflow is intentionally human-only and is not invoked by tests, deployment, `scripts/check`, or routine smoke automation.

1. Ensure the preconditions above are met. Run a read-only pass from nearby Bluetooth:

   ```bash
   papagz-probe
   ```

   No write occurs unless either `--write-temperature` or the guarded restoration-only `--write-power` is supplied with every confirmation.

2. Record the printed `identity.dev_id`, `confirmed_state.power`, `confirmed_state.target_temperature`, selected transport address, and the value shown on the physical display. Do not proceed if those observations are not attributable to the intended unit. The probe deliberately rejects live writes for a capability set that declares fractional temperature steps.

3. If a single temperature test is deliberately authorized, invoke a new process with all guards:

   ```bash
   papagz-probe \
     --address 'transport-address-from-read' \
     --allow-live-write \
     --write-temperature 21 \
     --confirm-target 'exact-DevID-from-read' \
     --confirm-original-temperature 19 \
     --confirm-original-power on
   ```

   The command first performs a read-only inspection, prints a checkpoint containing the original setpoint, original power state, and exact restoration behavior, reconnects, and rechecks the exact DevID plus the complete original power/temperature state before making one write. A changed identity or state aborts before `0xB006` is written. The write has no automatic retry or replay.

4. Wait for the command's matching `0xA1` output, then compare the raw confirmed target with the physical display. This is a mandatory stop point. If the display and readback disagree, stop for diagnosis and make no further writes. Do not turn the disagreement into an unattended restore loop.

5. If the observations agree and the test is complete, explicitly run every restoration command printed by the checkpoint, in order, after updating any changed transport address if necessary. For a unit that started ON, one command restores the setpoint. For a unit that started OFF, the exact plan uses two guarded writes: first restore the setpoint while the tested unit is ON, then run the printed `--write-power off` command to restore OFF. Each command is a separate human-invoked transaction with exact target, current setpoint, and current power confirmations. Do not run any restoration command automatically from a shell trap, test, timer, or deployment script.

The output records the final intended power and temperature explicitly. The probe is reversible only when the human completes the recorded plan and each readback matches; stopping after the first step of an originally-OFF plan leaves the unit ON and is not an exact restoration.
