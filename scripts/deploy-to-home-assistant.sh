#!/usr/bin/env bash
# Deploy only the PAPAGZ custom integration using existing SSH authentication.
set -euo pipefail

REPOSITORY="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE_DIR="${REPOSITORY}/custom_components/panasonic_papagz_ble"
HA_SCRIPT_ACTION="deployment failed"

RESTART_HA=1
while [[ $# -gt 0 ]]; do
    case "$1" in
        --no-restart)
            RESTART_HA=0
            shift
            ;;
        *)
            printf 'deployment failed: unknown argument: %s\n' "$1" >&2
            exit 1
            ;;
    esac
done

# shellcheck source=scripts/_ha_env.sh
source "${REPOSITORY}/scripts/_ha_env.sh"
load_ha_env "$REPOSITORY"

for command in ssh scp; do
    command -v "$command" >/dev/null 2>&1 || fail "$command is required"
done

CUSTOM_COMPONENTS_DIR="${HA_CONFIG_DIR}/custom_components"
DESTINATION_DIR="${CUSTOM_COMPONENTS_DIR}/panasonic_papagz_ble"
STAGING_DIR="${CUSTOM_COMPONENTS_DIR}/.panasonic_papagz_ble.staging"

printf 'Deploying %s to %s:%s\n' "$SOURCE_DIR/" "$REMOTE" "$DESTINATION_DIR/"
ssh "${SSH_OPTIONS[@]}" "$REMOTE" \
    "mkdir -p -- '${CUSTOM_COMPONENTS_DIR}' && rm -rf -- '${STAGING_DIR}' && mkdir -p -- '${STAGING_DIR}'"
scp -r -p "${SSH_OPTIONS[@]}" -- \
    "$SOURCE_DIR/." \
    "$REMOTE:$STAGING_DIR/"
ssh "${SSH_OPTIONS[@]}" "$REMOTE" \
    "rm -rf -- '${DESTINATION_DIR}' && mv -- '${STAGING_DIR}' '${DESTINATION_DIR}'"

if [[ "$RESTART_HA" -eq 1 ]]; then
    printf 'Restarting Home Assistant Core on %s...\n' "$REMOTE"
    ssh "${SSH_OPTIONS[@]}" "$REMOTE" "ha core restart"
    printf 'Deployed Panasonic PAPAGZ BLE integration and triggered Home Assistant restart.\n'
else
    printf 'Deployed Panasonic PAPAGZ BLE integration only (--no-restart; restart Home Assistant when code changed).\n'
fi
