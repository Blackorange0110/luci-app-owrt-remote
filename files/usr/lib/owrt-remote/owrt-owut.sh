#!/bin/sh
# owrt-owut — adapter mapping firmware-update.sh's contract onto the real owut CLI
# (OpenWrt 25.12.x attended-sysupgrade client). owut is a ucode program; the
# machine-readable entry points used here are:
#   owut dump -v            -> JSON build state, keys build.to.version / build.from.version
#   owut download -i <img>  -> builds, downloads, verifies; saves expected sha256 to <img-minus-ext>.sha256sums
#   owut list --format fs-user -> space-joined user-installed package names
#
# Contract (invoked by firmware-update.sh, resolved through PATH so tests can shim it):
#   owrt-owut check <json>             -> {"available":0|1,"target":"ver"}
#   owrt-owut download <image> <json>  -> {"downloaded":1,"sha256":"...","size":N}
#   owrt-owut list-installed <txt>     -> one package name per line
#
# Fail-closed: any owut/parse failure reports available=0 / downloaded=0 rather than
# risking a flash. The exact owut JSON keys and rev_code semantics must be re-validated
# against the owut version installed on the pilot routers (owut CLI varies by release).
set -eu
umask 077

ROOT="${OWRT_FIRMWARE_ROOT:-}"
OWUT_BIN="${OWUT_BIN:-owut}"
TMP="${OWRT_FIRMWARE_TMP:-${ROOT}/tmp/owrt-remote-firmware}"

json_esc() {
    printf '%s' "$1" | awk 'BEGIN{printf "\""}{if(NR>1)printf "\\n";gsub(/\\/,"\\\\");gsub(/\"/,"\\\"");gsub(/\r/,"");gsub(/\t/,"\\t");printf "%s",$0}END{printf "\""}'
}

cmd_check() {
    local out=$1 dump="$TMP/owut-dump.json" to from
    mkdir -p "$TMP"
    if ! "$OWUT_BIN" dump -v >"$dump" 2>/dev/null; then
        printf '{"available":0,"target":""}\n' >"$out"
        return 0
    fi
    to="$(jsonfilter -i "$dump" -e '@.build.to.version' 2>/dev/null || true)"
    from="$(jsonfilter -i "$dump" -e '@.build.from.version' 2>/dev/null || true)"
    if [ -n "$to" ] && [ "$to" != "$from" ]; then
        printf '{"available":1,"target":%s}\n' "$(json_esc "$to")" >"$out"
    else
        printf '{"available":0,"target":""}\n' >"$out"
    fi
}

cmd_download() {
    local image=$1 out=$2 sha size
    mkdir -p "$(dirname "$image")"
    if ! "$OWUT_BIN" download -i "$image" >/dev/null 2>&1; then
        printf '{"downloaded":0}\n' >"$out"
        return 1
    fi
    [ -s "$image" ] || { printf '{"downloaded":0}\n' >"$out"; return 1; }
    sha="$(cut -d' ' -f1 "${image%.*}.sha256sums" 2>/dev/null || true)"
    size="$(wc -c <"$image")"
    printf '{"downloaded":1,"sha256":"%s","size":%s}\n' "$sha" "$size" >"$out"
}

cmd_list() {
    local out=$1
    # fs-user prints "pkg1 pkg2 -removed-default ..."; drop removals (leading '-') and blanks.
    "$OWUT_BIN" list --format fs-user 2>/dev/null | tr ' ' '\n' | sed '/^$/d;/^-/d' >"$out"
}

case "${1:-}" in
    check) cmd_check "${2:?json}" ;;
    download) cmd_download "${2:?image}" "${3:?json}" ;;
    list-installed) cmd_list "${2:?txt}" ;;
    *) echo 'Usage: owrt-owut check|download|list-installed ...' >&2; exit 2 ;;
esac
