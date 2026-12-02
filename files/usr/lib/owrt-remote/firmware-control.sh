#!/bin/sh
# Firmware update commands delivered by authenticated Heartbeat. Never eval Hub input.
# Mirrors control.sh's xray_control_* pattern: 32-hex id idempotency, claim-before-execute,
# mkdir lock, procd worker, result.json. The actual state machine lives in
# firmware-update.sh; this file is the heartbeat-facing command layer.
#
# Heartbeat payload shape (alongside xray_command):
#   {"firmware_command":{"id":"<32hex>","action":"check|prepare|stage|commit|cancel|status",
#                        "parameters":{"sha256":"<64hex>"}}}
FIRMWARE_STATE="${OWRT_REMOTE_FIRMWARE_STATE:-/etc/owrt-remote/firmware}"
FIRMWARE_RUNTIME="${OWRT_REMOTE_FIRMWARE_RUNTIME:-/tmp/owrt-remote-firmware}"
FIRMWARE_SCRIPT="${OWRT_REMOTE_FIRMWARE_SCRIPT:-/usr/lib/owrt-remote/firmware-update.sh}"

firmware_control_lock() {
    local path owner self rest
    path="$1"
    mkdir -p "$FIRMWARE_RUNTIME" || return 1
    if ! mkdir "$path" 2>/dev/null; then
        owner="$(cat "$path/pid" 2>/dev/null)"
        case "$owner" in ''|*[!0-9]*) sleep 1; owner="$(cat "$path/pid" 2>/dev/null)" ;; esac
        case "$owner" in ''|*[!0-9]*) ;; *) kill -0 "$owner" 2>/dev/null && return 1 ;; esac
        mkdir "$path/reap" 2>/dev/null || return 1
        [ "$(cat "$path/pid" 2>/dev/null)" = "$owner" ] || { rmdir "$path/reap"; return 1; }
        rm -f "$path/pid"
        rmdir "$path/reap" "$path" 2>/dev/null || return 1
        mkdir "$path" 2>/dev/null || return 1
    fi
    self=$$
    [ ! -r /proc/self/stat ] || read -r self rest </proc/self/stat
    printf '%s\n' "$self" >"$path/pid"
}

firmware_control_save() (
    umask 077
    mkdir -p "$FIRMWARE_STATE" || return 1
    temp="$(mktemp "$FIRMWARE_STATE/.firmware-result.XXXXXX")" || return 1
    trap 'rm -f "$temp"' EXIT
    trap 'exit 1' INT TERM
    printf '{"id":%s,"action":%s,"status":%s,"rc":%s,"phase":%s,"message":%s,"boot":%s,"accepted":%s}\n' \
        "$(json_string "$1")" "$(json_string "$2")" "$(json_string "$3")" "$4" \
        "$(json_string "$5")" "$(json_string "$6")" \
        "$(json_string "$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)")" "$(safe_num "$(uptime_seconds)" 0)" >"$temp" &&
        mv -f "$temp" "$FIRMWARE_STATE/result.json"
    rc=$?; rm -f "$temp"; return "$rc"
)

firmware_control_result_json() {
    if [ -s "$FIRMWARE_STATE/result.json" ]; then
        head -c 4096 "$FIRMWARE_STATE/result.json"
    else
        printf null
    fi
}

firmware_control_dispatch() (
    id="$(jsonfilter -i "$1" -e '@.firmware_command.id' 2>/dev/null)"
    [ -n "$id" ] || return 0
    [ "${#id}" = 32 ] || return 1
    case "$id" in *[!a-f0-9]*) return 1 ;; esac
    action="$(jsonfilter -i "$1" -e '@.firmware_command.action' 2>/dev/null)"
    case "$action" in check|prepare|stage|commit|cancel|status) ;; *) return 1 ;; esac
    sha="$(jsonfilter -i "$1" -e '@.firmware_command.parameters.sha256' 2>/dev/null)"
    if [ "$action" = commit ]; then
        [ "${#sha}" = 64 ] || return 1
        case "$sha" in *[!0-9a-f]*) return 1 ;; esac
    fi
    firmware_control_lock "$FIRMWARE_RUNTIME/dispatch-lock" || return 0
    trap 'rm -f "$FIRMWARE_RUNTIME/dispatch-lock/pid"; rmdir "$FIRMWARE_RUNTIME/dispatch-lock" 2>/dev/null || true' EXIT
    trap 'exit 1' INT TERM
    previous="$(jsonfilter -i "$FIRMWARE_STATE/result.json" -e '@.id' 2>/dev/null)"
    [ "$previous" != "$id" ] || return 0
    state="$(jsonfilter -i "$FIRMWARE_STATE/result.json" -e '@.status' 2>/dev/null)"
    [ "$state" != running ] || return 0
    # Persist the claim before executing; duplicate deliveries/reboots cannot replay.
    firmware_control_save "$id" "$action" running 0 '' 'Команда прошивки принята агентом роутера.' || {
        log 'ОШИБКА: Firmware update: невозможно сохранить состояние команды; выполнение отменено'
        return 1
    }
    request="{\"name\":\"owrt-remote\",\"instances\":{\"firmware\":{\"command\":[\"/usr/sbin/owrt-remote\",\"firmware-control-worker\",\"$id\",\"$action\""
    [ "$action" != commit ] || request="$request,\"$sha\""
    request="$request\"],\"stdout\":true,\"stderr\":true}}}"
    if ! ubus call service add "$request" >/dev/null 2>&1; then
        firmware_control_save "$id" "$action" failed 1 '' 'procd не принял обработчик команды прошивки.'
        return 1
    fi
    log "Firmware update: команда=$id действие=$action принята через Heartbeat"
)

firmware_control_worker() (
    umask 077
    id="$1"; action="$2"; sha="${3:-}"
    [ "${#id}" = 32 ] || return 2
    case "$id" in *[!a-f0-9]*) return 2 ;; esac
    case "$action" in check|prepare|stage|commit|cancel|status) ;; *) return 2 ;; esac
    [ "$(jsonfilter -i "$FIRMWARE_STATE/result.json" -e '@.id' 2>/dev/null)" = "$id" ] || return 1
    [ "$(jsonfilter -i "$FIRMWARE_STATE/result.json" -e '@.action' 2>/dev/null)" = "$action" ] || return 1
    mkdir -p "$FIRMWARE_RUNTIME" || return 1
    firmware_control_lock "$FIRMWARE_RUNTIME/worker-lock" || return 1
    trap 'rm -f "$FIRMWARE_RUNTIME/output" "$FIRMWARE_RUNTIME/worker-lock/pid"; rmdir "$FIRMWARE_RUNTIME/worker-lock" 2>/dev/null || true' EXIT
    [ "$(jsonfilter -i "$FIRMWARE_STATE/result.json" -e '@.status' 2>/dev/null)" = running ] || return 0
    trap 'firmware_control_save "$id" "$action" interrupted 1 "" "Обработчик команды был остановлен."; exit 1' INT TERM
    rc=0
    # check/prepare (owut build+download) can take minutes: no 45s cap, unlike xray.
    if [ "$action" = commit ]; then
        "$FIRMWARE_SCRIPT" "$action" "$sha" >"$FIRMWARE_RUNTIME/output" 2>&1 || rc=$?
    else
        "$FIRMWARE_SCRIPT" "$action" >"$FIRMWARE_RUNTIME/output" 2>&1 || rc=$?
    fi
    message="$(tail -c 1200 "$FIRMWARE_RUNTIME/output" | sed -E '/[Aa]uthorization|hub_token|vless_uuid|[Pp]assword|[Pp]asswd|[?&](key|token)=/c\[секрет скрыт]')"
    phase="$(jsonfilter -i "$FIRMWARE_STATE/status.json" -e '@.phase' 2>/dev/null || true)"
    status=failed
    [ "$rc" != 0 ] || status=succeeded
    [ -n "$message" ] || message="Команда завершилась с rc=$rc; проверь статус прошивки."
    firmware_control_save "$id" "$action" "$status" "$rc" "$phase" "$message" || return 1
    log "Firmware update: команда=$id действие=$action результат=$status rc=$rc"
)
