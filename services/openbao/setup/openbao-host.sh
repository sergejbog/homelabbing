#!/bin/bash
# Host side of the openbao stack, run as root on the Pi. Komodo never runs
# this file; the owner does, once. README.md has the order.
#
#   sudo bash openbao-host.sh prep       folders and a new unseal key
#   sudo bash openbao-host.sh show-key   prints the unseal key, to save in Vaultwarden
#   sudo bash openbao-host.sh init       after the first deploy: sets it up, asks for your password
#   sudo bash openbao-host.sh machines   new logins for Komodo and the backup job
#   sudo bash openbao-host.sh reset-password   lost password: asks for the recovery key
#   sudo bash openbao-host.sh status     changes nothing
#
# Only show-key and init print a secret, and each says so.
set -euo pipefail
umask 077

BASE=/srv/openbao
S=$BASE/secrets
BAO_UID=65501 # keep in step with docker-compose.yaml
KOMODO_CREDS=/etc/komodo/secrets/openbao.env
DUMPS=/srv/backup/dumps/openbao
DUMP_SECRETS=/srv/backup/dump-secrets
NET=infisical_api

die() { echo "error: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "run as root (sudo)"

# The token goes through the environment, so it never shows in a process list.
bao() { docker exec -i -e BAO_TOKEN openbao bao "$@"; }
field() { python3 -c 'import json,sys
d = json.load(sys.stdin)
for k in sys.argv[1].split("."):
    d = d[int(k)] if isinstance(d, list) else d[k]
print(d)' "$1"; }

# write_secret <file> <owner:group> <mode>: the value comes on stdin.
write_secret() {
    cat > "$1.new"
    chown "$2" "$1.new"
    chmod "$3" "$1.new"
    mv -f "$1.new" "$1"
}

state() { # not-running, or initialized/sealed as true/false
    local j
    j="$(docker exec openbao bao status -format=json 2>/dev/null)" || true
    [ -n "$j" ] || { echo not-running; return; }
    printf '%s' "$j" | python3 -c 'import json,sys
d = json.load(sys.stdin)
print(str(d["initialized"]).lower() + "/" + str(d["sealed"]).lower())'
}

cmd_prep() {
    [ ! -e "$S/unseal.key" ] || die "$S/unseal.key exists; a new key would lose every secret"
    [ -z "$(ls -A "$BASE/data" 2>/dev/null)" ] || die "$BASE/data is not empty"
    install -d -o root -g root -m 0700 "$BASE" "$S"
    install -d -o "$BAO_UID" -g "$BAO_UID" -m 0700 "$BASE/data"
    install -d -o "$BAO_UID" -g "$BAO_UID" -m 0700 "$DUMPS"
    head -c 32 /dev/urandom | write_secret "$S/unseal.key" "root:$BAO_UID" 0440
    [ "$(stat -c %s "$S/unseal.key")" = 32 ] || die "the key is not 32 bytes"
    echo "made $BASE/data, $S/unseal.key and $DUMPS"
    echo "now run show-key and save the key in Vaultwarden"
}

cmd_show_key() {
    echo "SECRET, the unseal key as base64. Save it in Vaultwarden:"
    base64 -w0 "$S/unseal.key"; echo
    echo "to restore it: echo '<base64>' | base64 -d > $S/unseal.key"
}

# Logins for machines. OpenBao accepts them only from the infisical_api
# network, so a stolen one is useless through Traefik or another container.
# Batch tokens: a login writes nothing to the SD card.
cmd_machines() {
    local cidr role_id secret_id
    [ -n "${BAO_TOKEN:-}" ] || login_owner
    cidr="$(docker network inspect -f '{{range .IPAM.Config}}{{.Subnet}}{{end}}' "$NET")"
    [ -n "$cidr" ] || die "network $NET has no subnet"

    bao policy write pi-komodo - <<< 'path "homelab/data/*" { capabilities = ["read"] }' > /dev/null
    bao policy write backup - <<< 'path "sys/storage/raft/snapshot" { capabilities = ["read"] }' > /dev/null
    local name
    for name in pi-komodo backup; do
        # Deleting the role first ends every older login of it.
        bao delete "auth/approle/role/$name" < /dev/null > /dev/null
        printf '{"token_policies":"%s","token_type":"batch","token_ttl":"5m","token_no_default_policy":true,"secret_id_ttl":"0","secret_id_bound_cidrs":"%s","token_bound_cidrs":"%s"}' \
            "$name" "$cidr" "$cidr" | bao write "auth/approle/role/$name" - > /dev/null
        role_id="$(bao read -field=role_id "auth/approle/role/$name/role-id" < /dev/null)"
        secret_id="$(bao write -f -field=secret_id "auth/approle/role/$name/secret-id" < /dev/null)"
        [ -n "$role_id" ] && [ -n "$secret_id" ] || die "no login for $name"
        if [ "$name" = pi-komodo ]; then
            printf 'OPENBAO_ADDR=http://openbao:8200\nOPENBAO_ROLE_ID=%s\nOPENBAO_SECRET_ID=%s\n' "$role_id" "$secret_id" \
                | write_secret "$KOMODO_CREDS" root:root 0600
            echo "wrote $KOMODO_CREDS"
        else
            install -d -o root -g root -m 0700 "$DUMP_SECRETS"
            printf '%s' "$role_id" | write_secret "$DUMP_SECRETS/openbao_role_id" "root:$BAO_UID" 0640
            printf '%s' "$secret_id" | write_secret "$DUMP_SECRETS/openbao_secret_id" "root:$BAO_UID" 0640
            echo "wrote $DUMP_SECRETS/openbao_role_id and openbao_secret_id"
        fi
    done
}

login_owner() {
    local pw
    read -rsp "OpenBao password of owner: " pw; echo
    BAO_TOKEN="$(printf '%s' "$pw" | python3 -c 'import json,sys; print(json.dumps({"password": sys.stdin.read()}))' \
        | docker exec -i openbao bao write -field=token auth/userpass/login/owner -)" || die "login refused"
    export BAO_TOKEN
}

set_owner_password() {
    local pw pw2
    while :; do
        read -rsp "New password for the user 'owner' (12 characters or more): " pw; echo
        [ "${#pw}" -ge 12 ] || { echo "too short"; continue; }
        read -rsp "Again: " pw2; echo
        [ "$pw" = "$pw2" ] && break
        echo "not the same"
    done
    printf '%s' "$pw" | python3 -c 'import json,sys
print(json.dumps({"password": sys.stdin.read(), "token_policies": "owner", "token_ttl": "12h", "token_max_ttl": "12h"}))' \
        | bao write auth/userpass/users/owner - > /dev/null
    unset pw pw2
    echo "made the user owner"
}

cmd_init() {
    local out answer
    case "$(state)" in
        not-running) die "the openbao container is not running; deploy the stack first" ;;
        false/*)
            out="$(docker exec openbao bao operator init -recovery-shares=1 -recovery-threshold=1 -format=json)"
            printf '%s' "$out" | field recovery_keys_b64.0 | write_secret "$S/recovery_key" root:root 0600
            printf '%s' "$out" | field root_token | write_secret "$S/root_token" root:root 0600
            unset out
            echo "initialized" ;;
        *) [ -s "$S/root_token" ] || die "already set up"
            echo "continuing an interrupted setup" ;;
    esac
    local i
    for i in $(seq 1 30); do [ "$(state)" = true/false ] && break; sleep 1; done
    [ "$(state)" = true/false ] || die "still sealed; see: docker logs openbao"
    BAO_TOKEN="$(cat "$S/root_token")"
    export BAO_TOKEN
    for i in $(seq 1 30); do bao token lookup < /dev/null > /dev/null 2>&1 && break; sleep 1; done

    # Each step can run again after an interruption.
    bao secrets list -format=json < /dev/null | grep -q '"homelab/"' || bao secrets enable -path=homelab kv-v2 < /dev/null
    bao auth list -format=json < /dev/null | grep -q '"userpass/"' || bao auth enable userpass < /dev/null
    bao auth list -format=json < /dev/null | grep -q '"approle/"' || bao auth enable approle < /dev/null
    # The sign-in page then offers the username form right away.
    bao auth tune -listing-visibility=unauth userpass/ < /dev/null > /dev/null
    bao policy write owner - <<< 'path "*" { capabilities = ["create", "read", "update", "patch", "delete", "list", "sudo"] }' > /dev/null

    set_owner_password
    cmd_machines

    echo
    echo "SECRET, the recovery key. It makes a new admin login if you lose your password."
    echo "Save it in Vaultwarden:"
    cat "$S/recovery_key"
    read -rp "Type 'saved' when it is in Vaultwarden: " answer
    [ "$answer" = saved ] || die "stopped; run init again to see it once more"
    bao token revoke -self < /dev/null > /dev/null
    rm -f "$S/root_token" "$S/recovery_key"
    echo "done: the setup token is revoked and both files are deleted"
}

# OpenBao no longer lets anyone start this on a running server, so it runs a
# second one on the same data for a moment: no network, and that one setting
# changed. The real one is stopped meanwhile.
cmd_reset_password() {
    local key conf image t=openbao-reset attempt answer i
    read -rsp "Recovery key (from Vaultwarden): " key; echo
    [ -n "$key" ] || die "no key given"
    image="$(docker inspect -f '{{.Config.Image}}' openbao)"
    conf="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/etc/openbao"}}{{.Source}}{{end}}{{end}}' openbao)"
    sed 's/^  tls_disable .*/&\n  disable_unauthed_generate_root_endpoints = false/' "$conf/openbao.hcl" \
        | write_secret "$S/reset.hcl" "root:$BAO_UID" 0440
    trap 'docker stop openbao-reset > /dev/null 2>&1 || true; docker start openbao > /dev/null; rm -f /srv/openbao/secrets/reset.hcl' EXIT
    docker stop openbao > /dev/null
    docker run -d --rm --name "$t" --network none --user "$BAO_UID:$BAO_UID" --read-only --cap-drop ALL \
        --security-opt no-new-privileges:true --tmpfs /tmp -e BAO_ADDR=http://127.0.0.1:8200 \
        -v "$S/reset.hcl:/reset.hcl:ro" -v "$S/unseal.key:/run/secrets/unseal_key:ro" -v "$BASE/data:/openbao/data" \
        --entrypoint bao "$image" server -config=/reset.hcl > /dev/null
    for i in $(seq 1 30); do
        docker exec "$t" wget -q -O /dev/null http://127.0.0.1:8200/v1/sys/health 2>/dev/null && break
        sleep 1
    done
    # The body comes on stdin, so the key shows in no process list.
    api() { docker exec -i "$t" sh -c 'cat > /tmp/body && wget -q -O - --post-file=/tmp/body "http://127.0.0.1:8200/v1/sys/generate-root/$1"' api "$1"; }
    attempt="$(echo '{}' | api attempt)" || die "OpenBao refused to start a reset"
    answer="$(printf '%s\n%s' "$key" "$(printf '%s' "$attempt" | field nonce)" \
        | python3 -c 'import json,sys; k, n = sys.stdin.read().split("\n"); print(json.dumps({"key": k.strip(), "nonce": n}))' \
        | api update)" || die "that recovery key is wrong; the password is unchanged"
    BAO_TOKEN="$(printf '%s\n%s' "$attempt" "$answer" | python3 -c 'import base64,json,sys
a, b = (json.loads(x) for x in sys.stdin.read().strip().split("\n"))
e = b.get("encoded_token") or b["encoded_root_token"]
e = base64.b64decode(e + "=" * (-len(e) % 4))
print(bytes(x ^ y for x, y in zip(e, a["otp"].encode())).decode())')"
    export BAO_TOKEN
    bao() { docker exec -i -e BAO_TOKEN openbao-reset bao "$@"; }
    set_owner_password
    bao token revoke -self < /dev/null > /dev/null
    echo "done: sign in with the new password"
}

cmd_status() {
    echo "initialized/sealed: $(state)   (want true/false)"
    docker ps -a --filter name='^openbao$' --format '{{.Names}}  {{.Status}}'
    docker stats --no-stream --format '{{.Name}}  {{.MemUsage}}' openbao 2>/dev/null || true
    echo "-- files (values not shown)"
    find "$S" "$KOMODO_CREDS" "$DUMP_SECRETS" "$DUMPS" -type f \( -path "$S/*" -o -name '*openbao*' \) \
        -printf '%u:%g %m %5s bytes  %p\n' 2>/dev/null || true
}

case "${1:-}" in
    prep) cmd_prep ;;
    show-key) cmd_show_key ;;
    init) cmd_init ;;
    machines) cmd_machines ;;
    reset-password) cmd_reset_password ;;
    status) cmd_status ;;
    *) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
