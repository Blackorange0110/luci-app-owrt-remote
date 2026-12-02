#!/bin/sh
# OWRT Hub — first-boot recovery handler (prototype).
# Runs after sysupgrade on the new image. Reads the durable operation marker and,
# when the boot changed after an install-accepted commit, restores the custom
# layers that ASU does not preserve: uci config, custom packages, and the agent
# service. Reports success or recovery-required back through the marker.
# Root-relative via OWRT_FIRMWARE_ROOT; external commands (uci/opkg/ubus/jsonfilter)
# resolve through PATH so the logic is testable on a dev host.
set -eu
umask 077

ROOT="${OWRT_FIRMWARE_ROOT:-}"
FW_STATE="$ROOT/etc/owrt-remote/firmware"
FW_SNAPSHOT="$FW_STATE/snapshot"
FW_MARKER="$FW_STATE/operation.json"
FW_STATUS="$FW_STATE/status.json"
AGENT_INIT="$ROOT/etc/init.d/owrt-remote"

json_string() {
    printf '%s' "$1" | awk 'BEGIN{printf "\""}{if(NR>1)printf "\\n";gsub(/\\/,"\\\\");gsub(/\"/,"\\\"");gsub(/\r/,"");gsub(/\t/,"\\t");printf "%s",$0}END{printf "\""}'
}
now_ts() { date +%s; }
fw_boot_id() {
    cat "${FW_BOOT_ID_FILE:-/proc/sys/kernel/random/boot_id}" 2>/dev/null || printf 'unknown'
}

read_marker() {
    [ -s "$FW_MARKER" ] || return 1
    op="$(jsonfilter -i "$FW_MARKER" -e '@.op' 2>/dev/null || true)"
    boot_before="$(jsonfilter -i "$FW_MARKER" -e '@.boot_before' 2>/dev/null || true)"
    target="$(jsonfilter -i "$FW_MARKER" -e '@.target' 2>/dev/null || true)"
    sha256="$(jsonfilter -i "$FW_MARKER" -e '@.sha256' 2>/dev/null || true)"
    size="$(jsonfilter -i "$FW_MARKER" -e '@.size' 2>/dev/null || true)"
    phase="$(jsonfilter -i "$FW_MARKER" -e '@.phase' 2>/dev/null || true)"
    accepted_at="$(jsonfilter -i "$FW_MARKER" -e '@.accepted_at' 2>/dev/null || true)"
}

write_marker() {
    local p=$1
    { printf '{"op":"%s","boot_before":"%s","target":"%s","sha256":"%s","size":"%s","phase":"%s","accepted_at":"%s","created_at":%s}\n' \
        "$op" "$boot_before" "$target" "$sha256" "$size" "$p" "$accepted_at" "$(now_ts)"
    } >"$FW_MARKER.new"
    mv -f "$FW_MARKER.new" "$FW_MARKER"
}

write_status() {
    local status=$1 msg=$2
    { printf '{"ok":true,"id":"%s","status":"%s","phase":"%s","message":' "$op" "$status" "$phase"
      json_string "$msg"
      printf ',"target":"%s","boot":"%s","accepted_at":"%s","updated_at":%s}\n' \
        "$target" "$(fw_boot_id)" "$accepted_at" "$(now_ts)"
    } >"$FW_STATUS.new"
    mv -f "$FW_STATUS.new" "$FW_STATUS"
}

restore_config() {
    [ -s "$FW_SNAPSHOT/config.uci" ] || return 0
    uci import <"$FW_SNAPSHOT/config.uci"
}

restore_packages() {
    [ -s "$FW_SNAPSHOT/packages.txt" ] || return 0
    local pkg attempt=0
    while read -r pkg; do
        [ -n "$pkg" ] || continue
        attempt=0
        while ! opkg install "$pkg" >/dev/null 2>&1; do
            attempt=$((attempt+1))
            [ "$attempt" -lt 3 ] || return 1
            sleep 1
        done
    done <"$FW_SNAPSHOT/packages.txt"
}

ensure_agent() {
    [ -x "$AGENT_INIT" ] || return 1
    "$AGENT_INIT" enable >/dev/null 2>&1 || return 1
    "$AGENT_INIT" start >/dev/null 2>&1 || return 1
    # Real device: procd reports the heartbeat instance. The init script exposes
    # the same fact via `running`, which keeps the check mockable on a dev host.
    "$AGENT_INIT" running >/dev/null 2>&1
}

run() {
    read_marker || { printf 'no marker\n'; return 0; }
    # Only proceed on a real reboot after an accepted install; otherwise this is
    # a re-run on the same boot or a non-firmware boot — never touch the system.
    [ "$phase" = install-accepted ] || { printf 'not-install-accepted\n'; return 0; }
    [ "$(fw_boot_id)" != "$boot_before" ] || { printf 'same-boot\n'; return 0; }

    phase='recovering'
    write_marker recovering
    write_status recovering 'Восстановление кастомных слоёв после прошивки…'

    failed=0
    restore_config || failed=1
    restore_packages || failed=1
    ensure_agent || failed=1

    if [ "$failed" = 0 ]; then
        phase='success'
        write_marker success
        write_status success 'Восстановление завершено; управляющий канал и сервисы проверены.'
        printf 'recovered\n'
        return 0
    fi
    phase='recovery-required'
    write_marker recovery-required
    write_status recovery_required 'Восстановление не завершено; требуется ручное вмешательство.'
    printf 'recovery-required\n'
    return 1
}

mkdir -p "$FW_STATE"
run
