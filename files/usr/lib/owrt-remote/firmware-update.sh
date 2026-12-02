#!/bin/sh
# OWRT Hub — attended firmware update, agent side (prototype).
# Implements the pre-flash state machine from docs/FIRMWARE-UPDATE-TASK.md R3/R4/R5:
#   check -> prepare -> stage -> commit (irreversible) -> first-boot recovery.
# Root-relative via OWRT_FIRMWARE_ROOT so the transaction is testable on a dev host,
# the same way panel-update.sh uses OWRT_PANEL_ROOT.
#
# External commands are resolved through PATH so a test host can shim them:
#   owut check <json>             writes {"available":0|1,"target":"ver"}
#   owut download <image> <json>  builds+downloads the image to <image>, writes {"downloaded":1,"sha256":"...","size":N}
#   owut list-installed <txt>     writes one package name per line (custom packages to restore)
#   sysupgrade -l              prints the files sysupgrade will preserve
#   sysupgrade -v <image>      flashes; normally reboots, returning means unknown outcome
#   uci export / uci import    config snapshot / restore
#   opkg install <pkg>         package restore
# The real owut CLI adapter (auc/owut flags) is a follow-up; this prototype pins a
# minimal, mockable contract and the transaction around it.
set -eu
umask 077

ROOT="${OWRT_FIRMWARE_ROOT:-}"
FW_STATE="$ROOT/etc/owrt-remote/firmware"
FW_RUNTIME="$ROOT/tmp/owrt-remote-firmware"
FW_STAGE="$FW_RUNTIME/stage"
FW_SNAPSHOT="$FW_STATE/snapshot"
FW_MARKER="$FW_STATE/operation.json"
FW_STATUS="$FW_STATE/status.json"
FW_TRANSFER="$ROOT/etc/sysupgrade.conf"
FW_LAUNCHER="$ROOT/etc/uci-defaults/99-owrt-remote-recovery"
FW_RECOVERY="$ROOT/usr/lib/owrt-remote/first-boot-recovery.sh"

json_string() {
    printf '%s' "$1" | awk 'BEGIN{printf "\""}{if(NR>1)printf "\\n";gsub(/\\/,"\\\\");gsub(/\"/,"\\\"");gsub(/\r/,"");gsub(/\t/,"\\t");printf "%s",$0}END{printf "\""}'
}
safe_num() {
    case "$1" in ''|*[!0-9]*) printf '0' ;; *) printf '%s' "$1" ;; esac
}
now_ts() { date +%s; }
fw_boot_id() {
    cat "${FW_BOOT_ID_FILE:-/proc/sys/kernel/random/boot_id}" 2>/dev/null || printf 'unknown'
}
fw_current_version() {
    if [ -n "${FW_CURRENT_VERSION:-}" ]; then printf '%s' "$FW_CURRENT_VERSION"; return 0; fi
    if [ -s "$ROOT/etc/openwrt_release" ]; then
        sed -n "s/^DISTRIB_RELEASE='\([^']*\)'.*/\1/p" "$ROOT/etc/openwrt_release" | head -n 1
    else
        printf 'unknown'
    fi
}

# Global state for the current operation.
id=''; phase='idle'; message=''; target=''; sha256=''; size=''; boot_before=''; accepted_at=''; started=$(now_ts)

write_status() {
    local status=$1 msg=$2
    { printf '{"ok":true,"id":"%s","status":"%s","phase":"%s","message":' "$id" "$status" "$phase"
      json_string "$msg"
      printf ',"target":"%s","current":"%s","sha256":"%s","boot":"%s","accepted_at":"%s","updated_at":%s}\n' \
        "$target" "$(fw_current_version)" "$sha256" "$boot_before" "$accepted_at" "$(now_ts)"
    } >"$FW_STATUS.new"
    mv -f "$FW_STATUS.new" "$FW_STATUS"
}

write_marker() {
    local p=$1
    { printf '{"op":"%s","boot_before":"%s","target":"%s","sha256":"%s","size":"%s","phase":"%s","accepted_at":"%s","created_at":%s}\n' \
        "$id" "$boot_before" "$target" "$sha256" "$size" "$p" "$accepted_at" "$started"
    } >"$FW_MARKER.new"
    mv -f "$FW_MARKER.new" "$FW_MARKER"
}

read_marker() {
    [ -s "$FW_MARKER" ] || return 1
    id="$(jsonfilter -i "$FW_MARKER" -e '@.op' 2>/dev/null || true)"
    boot_before="$(jsonfilter -i "$FW_MARKER" -e '@.boot_before' 2>/dev/null || true)"
    target="$(jsonfilter -i "$FW_MARKER" -e '@.target' 2>/dev/null || true)"
    sha256="$(jsonfilter -i "$FW_MARKER" -e '@.sha256' 2>/dev/null || true)"
    size="$(jsonfilter -i "$FW_MARKER" -e '@.size' 2>/dev/null || true)"
    phase="$(jsonfilter -i "$FW_MARKER" -e '@.phase' 2>/dev/null || true)"
    accepted_at="$(jsonfilter -i "$FW_MARKER" -e '@.accepted_at' 2>/dev/null || true)"
    return 0
}

fw_lock() {
    local path=$1 owner
    mkdir -p "$FW_RUNTIME" || return 1
    if ! mkdir "$path" 2>/dev/null; then
        owner="$(cat "$path/pid" 2>/dev/null)"
        case "$owner" in ''|*[!0-9]*) sleep 1; owner="$(cat "$path/pid" 2>/dev/null)";; esac
        case "$owner" in ''|*[!0-9]*) ;; *) kill -0 "$owner" 2>/dev/null && return 1 ;; esac
        mkdir "$path/reap" 2>/dev/null || return 1
        [ "$(cat "$path/pid" 2>/dev/null)" = "$owner" ] || { rmdir "$path/reap"; return 1; }
        rm -f "$path/pid"
        rmdir "$path/reap" "$path" 2>/dev/null || return 1
        mkdir "$path" 2>/dev/null || return 1
    fi
    printf '%s\n' "$$" >"$path/pid"
}

fw_unlock() {
    rm -f "$1/pid"
    rmdir "$1" 2>/dev/null || true
}

# owut result contract: {"available":0|1,"target":"..."}
owut_check() {
    local out="$FW_RUNTIME/owut-check.json" avail
    mkdir -p "$FW_RUNTIME"
    owut check "$out"
    avail="$(jsonfilter -i "$out" -e '@.available' 2>/dev/null || true)"
    target="$(jsonfilter -i "$out" -e '@.target' 2>/dev/null || true)"
    [ "$avail" = 1 ]
}

# Snapshot custom layers: full uci config + package inventory of custom packages.
make_snapshot() {
    rm -rf "$FW_SNAPSHOT.new"
    mkdir -p "$FW_SNAPSHOT.new"
    uci export >"$FW_SNAPSHOT.new/config.uci"
    owut list-installed "$FW_SNAPSHOT.new/packages.txt"
    : >"$FW_SNAPSHOT.new/complete"
    rm -rf "$FW_SNAPSHOT"
    mv "$FW_SNAPSHOT.new" "$FW_SNAPSHOT"
}

# Ensure the first-boot handler, its launcher, the marker and the snapshot survive
# sysupgrade. Appends idempotently to /etc/sysupgrade.conf and verifies with -l.
stage_transfer() {
    local entry want
    mkdir -p "$(dirname "$FW_TRANSFER")" "$(dirname "$FW_LAUNCHER")" "$(dirname "$FW_RECOVERY")"
    # The launcher is a tiny wrapper that runs the recovery handler on first boot.
    printf '%s\n' '#!/bin/sh' 'sh /usr/lib/owrt-remote/first-boot-recovery.sh run' >"$FW_LAUNCHER"
    chmod 0755 "$FW_LAUNCHER"
    for entry in \
        /etc/uci-defaults/99-owrt-remote-recovery \
        /usr/lib/owrt-remote/first-boot-recovery.sh \
        /etc/owrt-remote/firmware/operation.json \
        /etc/owrt-remote/firmware/snapshot/ ; do
        grep -Fxq "$entry" "$FW_TRANSFER" 2>/dev/null || printf '%s\n' "$entry" >>"$FW_TRANSFER"
    done
    for want in \
        '/etc/uci-defaults/99-owrt-remote-recovery' \
        '/usr/lib/owrt-remote/first-boot-recovery.sh' \
        '/etc/owrt-remote/firmware/operation.json' \
        '/etc/owrt-remote/firmware/snapshot'; do
        sysupgrade -l | grep -Fq "$want" || { message="Состав переноса sysupgrade не содержит: $want"; return 1; }
    done
}

# ---------------------------------------------------------------------------
# Subcommand implementations
# ---------------------------------------------------------------------------

cmd_status() {
    if [ -s "$FW_STATUS" ]; then
        cat "$FW_STATUS"
    else
        phase=idle; write_status idle 'Прошивка не запускалась.'
    fi
}

cmd_check() {
    id="${FW_OP_ID:-op-$(now_ts)}"; phase='checking'; target=''; sha256=''; size=''; boot_before=$(fw_boot_id); accepted_at=''
    if ! owut_check; then
        phase='not-needed'; write_status current 'Установлена последняя версия прошивки.'
        return 0
    fi
    case "$target" in *[!0-9a-zA-Z_.-]*|'') phase='failed'; message='ASU вернул некорректную целевую версию.'; write_status failed "$message"; return 1 ;; esac
    phase='prepared'
    write_marker prepared
    write_status available "Доступно обновление прошивки: $target"
}

cmd_prepare() {
    read_marker || { phase='failed'; message='Нет подготовленной операции; сначала выполните check.'; write_status failed "$message"; return 1; }
    [ "$phase" = prepared ] || { message='Операция не в фазе prepared; сначала выполните check.'; write_status failed "$message"; return 1; }
    mkdir -p "$FW_STAGE"
    owut download "$FW_STAGE/image.bin" "$FW_RUNTIME/owut-download.json"
    local declared_sha declared_size actual actual_size
    declared_sha="$(jsonfilter -i "$FW_RUNTIME/owut-download.json" -e '@.sha256' 2>/dev/null || true)"
    declared_size="$(jsonfilter -i "$FW_RUNTIME/owut-download.json" -e '@.size' 2>/dev/null || true)"
    [ -s "$FW_STAGE/image.bin" ] || { message='ASU не подготовил образ.'; write_status failed "$message"; return 1; }
    actual=$(sha256sum "$FW_STAGE/image.bin"); actual=${actual%% *}
    actual_size=$(wc -c <"$FW_STAGE/image.bin")
    case "$declared_sha" in *[!0-9a-f]*) declared_sha='' ;; esac
    [ "${#declared_sha}" = 64 ] || { message='ASU не вернул хеш образа.'; write_status failed "$message"; return 1; }
    [ "$actual" = "$declared_sha" ] || { message='Контрольная сумма образа не совпала.'; write_status failed "$message"; return 1; }
    [ "$actual_size" = "$declared_size" ] || { message='Размер образа не совпал.'; write_status failed "$message"; return 1; }
    sha256=$actual; size=$actual_size
    write_marker prepared
    make_snapshot
    write_status ready "Образ проверен: sha256=$sha256, $size байт. Ожидается подтверждение."
}

cmd_stage() {
    read_marker || { phase='failed'; message='Нет подготовленной операции.'; write_status failed "$message"; return 1; }
    [ "$phase" = prepared ] || { message='Операция не в фазе prepared.'; write_status failed "$message"; return 1; }
    boot_before=$(fw_boot_id)
    phase='staged'
    write_marker staged
    if ! stage_transfer; then
        phase='failed'; write_status failed "$message"; return 1
    fi
    write_status staged 'Артефакты восстановления размещены в составе переноса. Ожидается подтверждение установки.'
}

# The irreversibility boundary. Once the marker flips to install-accepted,
# cancel is refused and a duplicate commit must not flash a second time.
cmd_commit() {
    local approved=$1
    [ "${#approved}" = 64 ] || { message='Недопустимый идентификатор образа.'; write_status failed "$message"; return 2; }
    case "$approved" in *[!0-9a-f]*) message='Недопустимый идентификатор образа.'; write_status failed "$message"; return 2 ;; esac
    read_marker || { phase='failed'; message='Нет подготовленной операции.'; write_status failed "$message"; return 1; }
    if [ "$phase" = install-accepted ] || [ "$phase" = install-outcome-unknown ] || [ "$phase" = recovering ] || [ "$phase" = success ]; then
        # Idempotent: never reflash an operation that already crossed the boundary.
        write_status "$phase" 'Операция уже прошла точку невозврата; повторная прошивка запрещена.'
        return 0
    fi
    [ "$phase" = staged ] || { message='Операция не в фазе staged; подтверждение недоступно.'; write_status failed "$message"; return 1; }
    [ "$approved" = "$sha256" ] || { message='Подтверждённый хеш не совпадает с подготовленным образом.'; write_status failed "$message"; return 1; }
    local actual
    actual=$(sha256sum "$FW_STAGE/image.bin"); actual=${actual%% *}
    [ "$actual" = "$sha256" ] || { message='Образ изменился после подготовки.'; write_status failed "$message"; return 1; }
    accepted_at=$(now_ts)
    phase='install-accepted'
    write_marker install-accepted   # atomic flip: cancel is refused from here on
    write_status awaiting-boot 'Установка принята; выполняется прошивка.'
    sysupgrade -v "$FW_STAGE/image.bin"
    # sysupgrade normally reboots; a return means the flash did not take place or
    # the outcome cannot be observed — never silently retry.
    phase='install-outcome-unknown'
    write_marker install-outcome-unknown
    write_status unknown 'Исход установки неизвестен: sysupgrade вернул управление. Требуется сверка состояния.'
    return 1
}

cmd_cancel() {
    read_marker 2>/dev/null || { phase='cancelled'; write_status cancelled 'Операция отменена.'; return 0; }
    case "$phase" in
        install-accepted|install-outcome-unknown|recovering|success)
            write_status "$phase" 'Отмена невозможна: операция прошла точку невозврата.'
            return 1 ;;
    esac
    rm -rf "$FW_STAGE"
    phase='cancelled'
    write_marker cancelled
    write_status cancelled 'Операция отменена до установки; стейджинг очищен.'
}

cmd_usage() {
    echo 'Usage: sh firmware-update.sh check|prepare|stage|commit SHA256|cancel|status' >&2
    return 2
}

# ---------------------------------------------------------------------------

mkdir -p "$FW_STATE" "$FW_RUNTIME"
case "${1:-}" in
    check) fw_lock "$FW_RUNTIME/op-lock" || { sh "$0" status; exit 0; }; cmd_check; rc=$?; fw_unlock "$FW_RUNTIME/op-lock"; exit $rc ;;
    prepare) fw_lock "$FW_RUNTIME/op-lock" || { sh "$0" status; exit 0; }; cmd_prepare; rc=$?; fw_unlock "$FW_RUNTIME/op-lock"; exit $rc ;;
    stage) fw_lock "$FW_RUNTIME/op-lock" || { sh "$0" status; exit 0; }; cmd_stage; rc=$?; fw_unlock "$FW_RUNTIME/op-lock"; exit $rc ;;
    commit) fw_lock "$FW_RUNTIME/op-lock" || { sh "$0" status; exit 0; }; cmd_commit "${2:-}"; rc=$?; fw_unlock "$FW_RUNTIME/op-lock"; exit $rc ;;
    cancel) fw_lock "$FW_RUNTIME/op-lock" || { sh "$0" status; exit 0; }; cmd_cancel; rc=$?; fw_unlock "$FW_RUNTIME/op-lock"; exit $rc ;;
    status) cmd_status ;;
    *) cmd_usage ;;
esac
