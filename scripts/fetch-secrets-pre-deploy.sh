#!/bin/bash

# Pre-deploy script: fetch a service's secrets into .env, from OpenBao for the
# stacks in OPENBAO_STACKS below and from Infisical for the others.
# Usage: ./fetch-secrets-pre-deploy.sh <service-name> [target-dir]
#   target-dir: where to write .env (default: services/<service-name> in this repo).
#   For stacks whose compose file lives in another repo, e.g. axiom-data.
#
# Or, for images that read secrets from files:
#        ./fetch-secrets-pre-deploy.sh <service-name> --files KEY...
#   Writes each KEY of the service's folder to
#   /etc/komodo/secrets/<service-name>/KEY (no newline at the end) instead of
#   .env. The compose file mounts them as `secrets:`. They stay on the Pi,
#   because Docker mounts them again at every container start, so there is no
#   post_deploy. The folder is root 0700; the files are 0444, so a container
#   can read the ones it mounts whatever its uid is.
#
# Runs inside Komodo Periphery on the Pi as a stack's pre_deploy command.
# The credentials never come from the repo checkout: they are in a root-only
# file that is placed by hand on the Pi, outside every checkout:
#
#   /etc/komodo/secrets/openbao.env  (root, 0600; services/openbao/setup writes it)
#     OPENBAO_ADDR=http://openbao:8200
#     OPENBAO_ROLE_ID=<pi-komodo role id>
#     OPENBAO_SECRET_ID=<pi-komodo secret id>
#
#   /etc/komodo/secrets/infisical.env  (root, 0600)
#     INFISICAL_API_URL=http://infisical-backend:8080/api
#     INFISICAL_PROJECT_ID=<Homelab project id>
#     INFISICAL_CLIENT_ID=<pi-komodo client id>
#     INFISICAL_CLIENT_SECRET=<pi-komodo client secret>
#
# The pi-komodo machine identity can only read the Homelab project's prod
# environment, and only over the internal infisical_api network: Traefik
# answers 403 on its login path. Root secrets (/) are written first, then
# /<service-name>, so service values win when a key is in both.
#
# In OpenBao, pi-komodo can only read homelab/, and only from that same
# network. A stack gets homelab/<service-name> and nothing else: there are no
# root secrets. Prints key names and counts only, never values.

set -euo pipefail

# Stacks that were moved to OpenBao (services/openbao/README.md).
OPENBAO_STACKS="koreader-updates"

SERVICE_NAME="${1:?usage: $0 <service-name> [target-dir]}"
ENVIRONMENT="prod"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
FILE_KEYS=()
if [ "${2:-}" = "--files" ]; then
    FILE_KEYS=("${@:3}")
    if [ "${#FILE_KEYS[@]}" -eq 0 ]; then
        echo "❌ --files needs at least one key"
        exit 1
    fi
    set -- "$1"
fi
SERVICE_PATH="${2:-${SCRIPT_DIR}/../services/${SERVICE_NAME}}"
ENV_FILE="${SERVICE_PATH}/.env"
if [[ " ${OPENBAO_STACKS} " == *" ${SERVICE_NAME} "* ]]; then
    STORE=OpenBao
    CREDS="${OPENBAO_CREDENTIALS_FILE:-/etc/komodo/secrets/openbao.env}"
else
    STORE=Infisical
    CREDS="${INFISICAL_CREDENTIALS_FILE:-/etc/komodo/secrets/infisical.env}"
fi
INFISICAL_BIN="${INFISICAL_BIN:-/etc/komodo/bin/infisical}"
SECRET_FILES_DIR="${SECRET_FILES_ROOT:-/etc/komodo/secrets}/${SERVICE_NAME}"

# The name becomes an Infisical folder path: no slashes, dots or spaces.
case "$SERVICE_NAME" in
    *[!a-z0-9_-]*)
        echo "❌ Bad service name: ${SERVICE_NAME}"
        exit 1
        ;;
esac
# A key becomes a file name and a shell variable name.
for key in "${FILE_KEYS[@]}"; do
    if ! [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
        echo "❌ Bad key name: ${key}"
        exit 1
    fi
done

echo "🔐 Fetching secrets from ${STORE} for ${SERVICE_NAME}..."

if [ "$STORE" = Infisical ] && [ ! -x "$INFISICAL_BIN" ]; then
    echo "❌ Infisical CLI not found at $INFISICAL_BIN"
    exit 1
fi

if [ ! -f "$CREDS" ]; then
    echo "❌ ${CREDS} not found"
    exit 1
fi
perm="$(stat -c '%u %a' "$CREDS")"
if [ "$perm" != "0 600" ]; then
    echo "❌ ${CREDS} must be owned by root with mode 0600 (it is: uid/mode ${perm})"
    exit 1
fi

# Read the keys without sourcing the file as shell code.
cred() {
    local v
    v="$(sed -n "s/^$1=//p" "$CREDS" | tail -n 1 | tr -d '\r')"
    if [ -z "$v" ]; then
        echo "❌ $1 missing in ${CREDS}" >&2
        return 1
    fi
    printf '%s' "$v"
}
# openbao <path>: calls OpenBao's API and prints the answer, or the reason it
# failed. A header or a body comes on stdin, so no secret shows in a process
# list.
openbao() {
    local path="$1" answer code
    shift
    if ! answer="$(curl -sS --max-time 20 -w '\n%{http_code}' "$@" "${OPENBAO_ADDR}/v1/${path}")"; then
        echo "❌ OpenBao can't be reached at ${OPENBAO_ADDR}" >&2
        return 1
    fi
    code="${answer##*$'\n'}"
    case "$code" in
        200) printf '%s' "${answer%$'\n'*}" ;;
        404) echo "❌ OpenBao has no secret ${path/\/data\//\/}. Make it first." >&2; return 1 ;;
        400|403) echo "❌ OpenBao refused Komodo's login. New one: openbao-host.sh machines (services/openbao)" >&2; return 1 ;;
        503) echo "❌ OpenBao is sealed or not set up yet (docker logs openbao)" >&2; return 1 ;;
        *) echo "❌ OpenBao answered ${code} for ${path}" >&2; return 1 ;;
    esac
}

if [ "$STORE" = OpenBao ]; then
    OPENBAO_ADDR="$(cred OPENBAO_ADDR)"
    role_id="$(cred OPENBAO_ROLE_ID)"
    secret_id="$(cred OPENBAO_SECRET_ID)"
    echo "🔑 Authenticating with OpenBao..."
    login="$(printf '{"role_id":"%s","secret_id":"%s"}' "$role_id" "$secret_id" \
        | openbao auth/approle/login --data @-)"
    token="$(printf '%s' "$login" | perl -MJSON::PP -0777 -ne 'print decode_json($_)->{auth}{client_token}')"
    SECRETS_JSON="$(printf 'X-Vault-Token: %s' "$token" | openbao "homelab/data/${SERVICE_NAME}" -H @-)"
    unset role_id secret_id login token
else
    INFISICAL_API_URL="$(cred INFISICAL_API_URL)"
    INFISICAL_PROJECT_ID="$(cred INFISICAL_PROJECT_ID)"
    INFISICAL_UNIVERSAL_AUTH_CLIENT_ID="$(cred INFISICAL_CLIENT_ID)"
    INFISICAL_UNIVERSAL_AUTH_CLIENT_SECRET="$(cred INFISICAL_CLIENT_SECRET)"
    # The CLI reads the client id and secret from the environment, so they never
    # appear in a process list.
    export INFISICAL_API_URL INFISICAL_UNIVERSAL_AUTH_CLIENT_ID INFISICAL_UNIVERSAL_AUTH_CLIENT_SECRET
    export INFISICAL_DISABLE_UPDATE_CHECK=true INFISICAL_DISABLE_TELEMETRY=true

    echo "🔑 Authenticating with Infisical..."
    if ! INFISICAL_TOKEN="$("$INFISICAL_BIN" login --method=universal-auth --plain --silent)" \
        || [ -z "$INFISICAL_TOKEN" ]; then
        echo "❌ Failed to authenticate with Infisical"
        exit 1
    fi
    unset INFISICAL_UNIVERSAL_AUTH_CLIENT_SECRET
    export INFISICAL_TOKEN
fi
echo "✅ Authentication successful"

umask 077

if [ "${#FILE_KEYS[@]}" -gt 0 ]; then
    mkdir -p "$SECRET_FILES_DIR"
    chmod 0700 "$SECRET_FILES_DIR"
    # Everything goes to a temp folder first: if one key is missing, no file
    # of the running stack changes.
    tmp="$(mktemp -d "${SECRET_FILES_DIR}/.new.XXXXXX")"
    trap 'rm -rf "$tmp"' EXIT
    if [ "$STORE" = OpenBao ]; then
        printf '%s' "$SECRETS_JSON" | perl -MJSON::PP -e '
            use strict;
            local $/;
            my $all = decode_json(<STDIN>)->{data}{data};
            my $dir = shift @ARGV;
            for my $key (@ARGV) {
                my $value = $all->{$key};
                if (!defined $value || ref $value || $value eq "") {
                    print "❌ $key is missing or empty in OpenBao\n";
                    exit 1;
                }
                utf8::encode($value);
                open(my $file, ">:raw", "$dir/$key") or die "❌ $key: $!\n";
                print $file $value;
                close($file) or die "❌ $key: $!\n";
            }
        ' "$tmp" "${FILE_KEYS[@]}"
    else
        # `infisical run` hands over the exact values, with no dotenv quoting to
        # undo. printf is a shell builtin, so no value shows in a process list.
        unset "${FILE_KEYS[@]}"
        "$INFISICAL_BIN" run --silent --log-level=error --env="${ENVIRONMENT}" \
            --projectId="${INFISICAL_PROJECT_ID}" \
            --path="/${SERVICE_NAME}" \
            -- bash -c '
                dir="$1"; shift
                for key in "$@"; do
                    if [ -z "${!key:-}" ]; then
                        echo "❌ ${key} is missing or empty in Infisical"
                        exit 1
                    fi
                    printf "%s" "${!key}" > "${dir}/${key}"
                done
            ' write-secret-files "$tmp" "${FILE_KEYS[@]}"
    fi

    # If a container was ever started before its file existed, Docker made an
    # empty folder with the file's name. rmdir removes only an empty one.
    for key in "${FILE_KEYS[@]}"; do
        if [ -d "${SECRET_FILES_DIR}/${key}" ]; then
            rmdir "${SECRET_FILES_DIR}/${key}"
        fi
    done

    changed=()
    for key in "${FILE_KEYS[@]}"; do
        chmod 0444 "${tmp}/${key}"
        # An unchanged file keeps its inode, which running containers mount.
        if ! cmp -s "${tmp}/${key}" "${SECRET_FILES_DIR}/${key}"; then
            mv -fT "${tmp}/${key}" "${SECRET_FILES_DIR}/${key}"
            changed+=("$key")
        fi
    done
    echo "✅ ${#FILE_KEYS[@]} secret files in ${SECRET_FILES_DIR}, new or changed: ${changed[*]:-none}"
    exit 0
fi

# Write to a private temp file next to the target, then move it into place,
# so a failed export never leaves a half-written .env behind.
tmp="$(mktemp "${SERVICE_PATH}/.env.XXXXXX")"
trap 'rm -f "$tmp"' EXIT

if [ "$STORE" = OpenBao ]; then
    # In single quotes, Compose takes a value as it is ($ and # included).
    printf '%s' "$SECRETS_JSON" | perl -MJSON::PP -e '
        use strict;
        local $/;
        my $all = decode_json(<STDIN>)->{data}{data};
        for my $key (sort keys %$all) {
            my $value = $all->{$key};
            my $why = $key !~ /^[A-Za-z_][A-Za-z0-9_]*\z/ ? "is not a valid name"
                : !defined $value || ref $value ? "is not plain text"
                : $value =~ /[\x27\r\n]/ ? "has a single quote or a line break, which .env can\x27t hold: use --files"
                : "";
            if ($why) { print STDERR "❌ $key $why\n"; exit 1; }
            utf8::encode($value);
            print "$key=\x27$value\x27\n";
        }
    ' > "$tmp"
else
    "$INFISICAL_BIN" export --env="${ENVIRONMENT}" \
        --projectId="${INFISICAL_PROJECT_ID}" \
        --path="/" \
        --format=dotenv > "$tmp"

    "$INFISICAL_BIN" export --env="${ENVIRONMENT}" \
        --projectId="${INFISICAL_PROJECT_ID}" \
        --path="/${SERVICE_NAME}" \
        --format=dotenv >> "$tmp"
fi

mv -f "$tmp" "$ENV_FILE"
trap - EXIT

echo "✅ Secrets fetched and saved to ${ENV_FILE}"
echo "📝 Total secrets: $(grep -cE '^[A-Za-z_][A-Za-z0-9_]*=' "$ENV_FILE" || true)"
