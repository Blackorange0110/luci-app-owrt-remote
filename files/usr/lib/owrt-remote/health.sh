#!/bin/sh
# Hardware Health & Overlay Protection module for OWRT Hub (BusyBox ash).
# Strictly read-only during telemetry collection: never clears kernel or syslog ring buffers.

health_json_escape() {
	printf '%s' "$1" | awk 'BEGIN{printf "\""}{if(NR>1)printf "\\n";gsub(/\\/,"\\\\");gsub(/\"/,"\\\"");gsub(/\r/,"");gsub(/\t/,"\\t");printf "%s",$0}END{printf "\""}'
}

health_read_int_or_null() {
	local file="$1" val
	if [ -r "$file" ]; then
		val="$(cat "$file" 2>/dev/null | tr -d ' \t\r\n')"
		case "$val" in
			''|*[!0-9]*) printf 'null' ;;
			*) printf '%s' "$val" ;;
		esac
	else
		printf 'null'
	fi
}

health_mtd_json() {
	local sep="" m dir name mtype size ecc corr bad bbt
	printf '['
	for dir in /sys/class/mtd/mtd[0-9]*; do
		[ -d "$dir" ] || continue
		m="${dir##*/}"
		# Skip read-only alias devices (e.g. mtd0ro) to avoid duplicate entries.
		case "$m" in *ro) continue ;; esac
		name="$(cat "$dir/name" 2>/dev/null | tr -d '\r\n')"
		mtype="$(cat "$dir/type" 2>/dev/null | tr -d '\r\n')"
		size="$(health_read_int_or_null "$dir/size")"
		ecc="$(health_read_int_or_null "$dir/ecc_failures")"
		corr="$(health_read_int_or_null "$dir/corrected_bits")"
		bad="$(health_read_int_or_null "$dir/bad_blocks")"
		bbt="$(health_read_int_or_null "$dir/bbt_blocks")"
		printf '%s{"dev":%s,"name":%s,"type":%s,"size":%s,"ecc_failures":%s,"corrected_bits":%s,"bad_blocks":%s,"bbt_blocks":%s}' \
			"$sep" \
			"$(health_json_escape "$m")" \
			"$(health_json_escape "${name:-unknown}")" \
			"$(health_json_escape "${mtype:-unknown}")" \
			"$size" "$ecc" "$corr" "$bad" "$bbt"
		sep=","
	done
	printf ']'
}

health_emmc_json() {
	local sep="" dir dev sectors
	printf '['
	for dir in /sys/block/mmcblk[0-9]*; do
		[ -d "$dir" ] || continue
		dev="${dir##*/}"
		sectors="$(health_read_int_or_null "$dir/size")"
		printf '%s{"dev":%s,"type":"emmc","sectors":%s}' "$sep" "$(health_json_escape "$dev")" "$sectors"
		sep=","
	done
	printf ']'
}

health_ubi_json() {
	local udir="/sys/class/ubi/ubi0"
	if [ ! -d "$udir" ]; then
		printf 'null'
		return 0
	fi
	local bad_peb max_ec avail total corr_vols=0 vf vval
	bad_peb="$(health_read_int_or_null "$udir/bad_peb_count")"
	max_ec="$(health_read_int_or_null "$udir/max_ec")"
	avail="$(health_read_int_or_null "$udir/avail_eraseblocks")"
	total="$(health_read_int_or_null "$udir/total_eraseblocks")"
	for vf in /sys/class/ubi/ubi0_*/corrupted; do
		[ -r "$vf" ] || continue
		vval="$(cat "$vf" 2>/dev/null | tr -d ' \t\r\n')"
		case "$vval" in ''|*[!0-9]*) ;; *) corr_vols=$((corr_vols + vval)) ;; esac
	done
	printf '{"bad_peb_count":%s,"max_ec":%s,"avail_eraseblocks":%s,"total_eraseblocks":%s,"corrupted_volumes":%s}' \
		"$bad_peb" "$max_ec" "$avail" "$total" "$corr_vols"
}

health_dmesg_ubifs_errors() {
	if command -v dmesg >/dev/null 2>&1; then
		local cnt
		cnt="$(dmesg 2>/dev/null | grep -ci 'UBIFS error' 2>/dev/null || true)"
		case "$cnt" in ''|*[!0-9]*) printf '0' ;; *) printf '%s' "$cnt" ;; esac
	else
		printf 'null'
	fi
}

health_dmesg_ubi_errors() {
	if command -v dmesg >/dev/null 2>&1; then
		local cnt
		cnt="$(dmesg 2>/dev/null | grep -ciE 'ubi[0-9]+ error' 2>/dev/null || true)"
		case "$cnt" in ''|*[!0-9]*) printf '0' ;; *) printf '%s' "$cnt" ;; esac
	else
		printf 'null'
	fi
}

health_overlay_ro() {
	awk '$2 == "/overlay" || $2 == "/rom/overlay" { if (("," $4 ",") ~ /,ro,/) { print "true"; found=1; exit } else { print "false"; found=1; exit } } END { if (!found) print "null" }' /proc/mounts 2>/dev/null || printf 'null'
}

health_overlay_stats() {
	df -Pk /overlay 2>/dev/null | awk 'NR==2 {
		pct=$5; gsub(/%/, "", pct);
		if ($2 ~ /^[0-9]+$/ && $3 ~ /^[0-9]+$/ && $4 ~ /^[0-9]+$/ && pct ~ /^[0-9]+$/) {
			printf "%s %s %s %s", $2, $3, $4, pct;
			found=1
		}
	} END { if (!found) printf "null null null null" }'
}

health_json() {
	local boot_id ov_stats ov_total ov_used ov_avail ov_pct ov_ro
	local ubifs_err ubi_err mem_total mem_avail load1 uptime_s
	boot_id="$(cat /proc/sys/kernel/random/boot_id 2>/dev/null | tr -d '\r\n')"
	ov_stats="$(health_overlay_stats)"
	set -- $ov_stats
	ov_total="${1:-null}"; ov_used="${2:-null}"; ov_avail="${3:-null}"; ov_pct="${4:-null}"
	ov_ro="$(health_overlay_ro)"
	ubifs_err="$(health_dmesg_ubifs_errors)"
	ubi_err="$(health_dmesg_ubi_errors)"
	mem_total="$(awk '/^MemTotal:/{print $2; found=1; exit} END{if(!found)print "null"}' /proc/meminfo 2>/dev/null)"
	mem_avail="$(awk '/^MemAvailable:/{print $2; found=1; exit} /^MemFree:/&&!a{a=$2} END{if(!found)print (a?a:"null")}' /proc/meminfo 2>/dev/null)"
	load1="$(awk '{print $1; found=1; exit} END{if(!found)print "null"}' /proc/loadavg 2>/dev/null)"
	uptime_s="$(awk -F. '{print $1; found=1; exit} END{if(!found)print "null"}' /proc/uptime 2>/dev/null)"

	printf '{'
	printf '"boot_id":%s,' "$(health_json_escape "$boot_id")"
	printf '"uptime_s":%s,' "$uptime_s"
	printf '"load1":%s,' "$load1"
	printf '"mem_total_kb":%s,"mem_available_kb":%s,' "$mem_total" "$mem_avail"
	printf '"overlay":{"total_kb":%s,"used_kb":%s,"avail_kb":%s,"used_pct":%s,"read_only":%s},' \
		"$ov_total" "$ov_used" "$ov_avail" "$ov_pct" "$ov_ro"
	printf '"mtd":%s,' "$(health_mtd_json)"
	printf '"emmc":%s,' "$(health_emmc_json)"
	printf '"ubi":%s,' "$(health_ubi_json)"
	printf '"ubifs_errors":%s,"ubi_errors":%s' "$ubifs_err" "$ubi_err"
	printf '}'
}

overlay_audit_json() {
	# Read-only analysis of /overlay: large files and duplicate migration xray.gz.
	local mig_file="/etc/owrt-remote/migration/xray.gz"
	local mig_bytes="0" cache_ok=false cache_file=""
	if [ -e "$mig_file" ]; then
		mig_bytes="$(wc -c <"$mig_file" 2>/dev/null | tr -d ' \t\r\n' || printf '0')"
	fi
	for f in /overlay/owrt-remote/xray-cache/*.gz /etc/owrt-remote/xray-cache/*.gz; do
		[ -s "$f" ] || continue
		if gzip -t "$f" 2>/dev/null; then
			cache_ok=true
			cache_file="$f"
			break
		fi
	done
	local ubifs_err ov_ro
	ubifs_err="$(health_dmesg_ubifs_errors)"
	ov_ro="$(health_overlay_ro)"
	printf '{"migration_xray_present":%s,"migration_xray_bytes":%s,"valid_cache_present":%s,"valid_cache_path":%s,"ubifs_errors":%s,"overlay_ro":%s,"safe_to_clean_migration":%s}' \
		"$([ -e "$mig_file" ] && printf true || printf false)" \
		"$mig_bytes" \
		"$cache_ok" \
		"$(health_json_escape "$cache_file")" \
		"$ubifs_err" \
		"$ov_ro" \
		"$([ -e "$mig_file" ] && [ "$cache_ok" = "true" ] && [ "$ubifs_err" = "0" ] && [ "$ov_ro" = "false" ] && printf true || printf false)"
}

overlay_clean_migration() {
	# Explicit cleanup only. Refuses if FS errors exist or replacement cache is unverified.
	local mig_file="/etc/owrt-remote/migration/xray.gz"
	[ -e "$mig_file" ] || { printf '{"ok":true,"removed":false,"reason":"not_present"}\n'; return 0; }
	local ubifs_err ov_ro
	ubifs_err="$(health_dmesg_ubifs_errors)"
	ov_ro="$(health_overlay_ro)"
	if [ "$ubifs_err" != "0" ] || [ "$ov_ro" = "true" ]; then
		printf '{"ok":false,"removed":false,"error":"filesystem_errors_or_readonly"}\n'
		return 1
	fi
	local cache_ok=false f
	for f in /overlay/owrt-remote/xray-cache/*.gz /etc/owrt-remote/xray-cache/*.gz; do
		[ -s "$f" ] || continue
		if gzip -t "$f" 2>/dev/null && [ "$(wc -c <"$f" 2>/dev/null || echo 0)" -gt 1048576 ]; then
			cache_ok=true
			break
		fi
	done
	if [ "$cache_ok" != "true" ]; then
		printf '{"ok":false,"removed":false,"error":"no_verified_replacement_cache"}\n'
		return 1
	fi
	rm -f "$mig_file"
	printf '{"ok":true,"removed":true,"path":"%s"}\n' "$mig_file"
}
