#!/bin/sh
# Backup Manager client helper for OWRT Hub (BusyBox ash).
# Works in Standalone and server-managed modes without leaking secrets.

backup_preflight_json() {
	local sysup_ok=false tmp_free_kb=0 file_count=0
	[ -x /sbin/sysupgrade ] && sysup_ok=true
	tmp_free_kb="$(df -Pk "${TMPDIR:-/tmp}" 2>/dev/null | awk 'NR==2 { print $4 }' || printf '0')"
	case "$tmp_free_kb" in ''|*[!0-9]*) tmp_free_kb=0 ;; esac
	if [ "$sysup_ok" = "true" ]; then
		file_count="$(/sbin/sysupgrade -l 2>/dev/null | wc -l | tr -d ' \t\r\n' || printf '0')"
		case "$file_count" in ''|*[!0-9]*) file_count=0 ;; esac
	fi
	local enough_tmp=false
	[ "$tmp_free_kb" -ge 2048 ] && enough_tmp=true
	printf '{"sysupgrade_available":%s,"tmp_free_kb":%s,"tmp_space_ok":%s,"preserved_files_count":%s}' \
		"$sysup_ok" "$tmp_free_kb" "$enough_tmp" "$file_count"
}

backup_create_verified() {
	# Creates a verified sysupgrade -k -b archive at target_path (or /tmp).
	local out_file="$1"
	[ -n "$out_file" ] || return 1
	[ -x /sbin/sysupgrade ] || return 1
	local free_kb
	free_kb="$(df -Pk "$(dirname "$out_file")" 2>/dev/null | awk 'NR==2 { print $4 }' || printf '0')"
	case "$free_kb" in ''|*[!0-9]*) free_kb=0 ;; esac
	[ "$free_kb" -ge 2048 ] || return 2

	local tmp_out="${out_file}.tmp.$$"
	trap 'rm -f "$tmp_out"' EXIT
	/sbin/sysupgrade -k -b "$tmp_out" >/dev/null 2>&1 || { rm -f "$tmp_out"; return 1; }
	[ -s "$tmp_out" ] || { rm -f "$tmp_out"; return 1; }
	if ! gzip -t "$tmp_out" >/dev/null 2>&1 || ! tar -tzf "$tmp_out" >/dev/null 2>&1; then
		rm -f "$tmp_out"
		return 3
	fi
	local digest size_bytes
	digest="$(sha256sum "$tmp_out" 2>/dev/null | awk '{print $1}')"
	size_bytes="$(wc -c <"$tmp_out" 2>/dev/null | tr -d ' \t\r\n')"
	mv -f "$tmp_out" "$out_file" || { rm -f "$tmp_out"; return 1; }
	trap - EXIT
	printf '{"ok":true,"path":"%s","size_bytes":%s,"sha256":"%s","tar_ok":true}\n' \
		"$out_file" "${size_bytes:-0}" "$digest"
}
