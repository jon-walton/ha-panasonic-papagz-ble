#!/usr/bin/env bash
# Deploy only the PAPAGZ custom integration using existing SSH authentication.
set -euo pipefail

REPOSITORY="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${PAPAGZ_DEPLOY_ENV_FILE:-${REPOSITORY}/.env}"
SOURCE_DIR="${REPOSITORY}/custom_components/panasonic_papagz_ble"

fail() {
    printf 'deployment failed: %s\n' "$*" >&2
    exit 1
}

if [[ ! -f "$ENV_FILE" ]]; then
    fail "PAPAGZ deployment environment file is missing: $ENV_FILE (copy .env.example to .env)"
fi

# Do not allow a shell environment or a caller's exported variables to supply a
# host, user, or config path that is absent from the explicit local config file.
unset HA_HOST HA_USER HA_CONFIG_DIR
# shellcheck disable=SC1090
source "$ENV_FILE"

if [[ -z "${HA_HOST:-}" ]]; then
    fail "HA_HOST is required in the local deployment environment"
fi
if [[ -z "${HA_USER:-}" ]]; then
    fail "HA_USER is required in the local deployment environment"
fi
if [[ -z "${HA_CONFIG_DIR:-}" ]]; then
    fail "HA_CONFIG_DIR is required in the local deployment environment"
fi

while [[ "$HA_CONFIG_DIR" == */ && "$HA_CONFIG_DIR" != "/" ]]; do
    HA_CONFIG_DIR="${HA_CONFIG_DIR%/}"
done

if [[ ! "$HA_HOST" =~ ^[A-Za-z0-9._:-]+$ ]]; then
    fail "HA_HOST is unsafe: $HA_HOST"
fi
if [[ ! "$HA_USER" =~ ^[A-Za-z0-9._-]+$ ]]; then
    fail "HA_USER is unsafe: $HA_USER"
fi
if [[ ! "$HA_CONFIG_DIR" =~ ^/[A-Za-z0-9/._+-]+$ || "$HA_CONFIG_DIR" == "/" ]]; then
    fail "HA_CONFIG_DIR is unsafe: $HA_CONFIG_DIR"
fi

for command in ssh rsync; do
    command -v "$command" >/dev/null 2>&1 || fail "$command is required"
done

CUSTOM_COMPONENTS_DIR="${HA_CONFIG_DIR}/custom_components"
DESTINATION_DIR="${CUSTOM_COMPONENTS_DIR}/panasonic_papagz_ble"
REMOTE="${HA_USER}@${HA_HOST}"
SSH_OPTIONS=(-o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10)

printf 'Deploying %s to %s:%s\n' "$SOURCE_DIR/" "$REMOTE" "$DESTINATION_DIR/"
ssh "${SSH_OPTIONS[@]}" "$REMOTE" "mkdir -p -- ${CUSTOM_COMPONENTS_DIR}"
rsync -az --delete -e "ssh ${SSH_OPTIONS[*]}" -- \
    "$SOURCE_DIR/" \
    "$REMOTE:$DESTINATION_DIR/"

printf 'Deployed Panasonic PAPAGZ BLE integration only. Restart Home Assistant when code changed.\n'
