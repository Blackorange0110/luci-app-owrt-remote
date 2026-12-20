#!/bin/sh
# Optional MAC Integrity & Mesh Monitor module for OWRT Hub (BusyBox ash).
# Strictly read-only: reads sysfs /sys/class/net and iw station dump without
# reading raw NAND/Factory partitions.

mm_json_escape() {
	printf '%s' "$1" | awk 'BEGIN{printf "\""}{if(NR>1)printf "\\n";gsub(/\\/,"\\\\");gsub(/\"/,"\\\"");gsub(/\r/,"");gsub(/\t/,"\\t");printf "%s",$0}END{printf "\""}'
}

mac_runtime_json() {
	local sep="" dir ifname mac assign role
	printf '['
	for dir in /sys/class/net/*; do
		[ -d "$dir" ] || continue
		ifname="${dir##*/}"
		case "$ifname" in lo|sit*|tun*|tailscale*|wg*) continue ;; esac
		[ -r "$dir/address" ] || continue
		mac="$(cat "$dir/address" 2>/dev/null | tr 'A-F' 'a-f' | tr -d ' \t\r\n')"
		[ -n "$mac" ] || continue
		assign="$(cat "$dir/addr_assign_type" 2>/dev/null | tr -d ' \t\r\n')"
		case "$assign" in ''|*[!0-9]*) assign="null" ;; esac
		case "$ifname" in
			br-lan*) role="lan" ;;
			wan*|eth0.2) role="wan" ;;
			*mesh*) role="mesh" ;;
			phy*|wlan*|wl*) role="wifi" ;;
			*) role="other" ;;
		esac
		printf '%s{"ifname":%s,"role":"%s","mac":%s,"addr_assign_type":%s}' \
			"$sep" "$(mm_json_escape "$ifname")" "$role" "$(mm_json_escape "$mac")" "$assign"
		sep=","
	done
	printf ']'
}

mesh_status_json() {
	local stp="null" sep="" ifname estab
	if [ -r /sys/class/net/br-lan/bridge/stp_state ]; then
		stp="$(cat /sys/class/net/br-lan/bridge/stp_state 2>/dev/null | tr -d ' \t\r\n')"
		case "$stp" in ''|*[!0-9]*) stp="null" ;; esac
	fi
	printf '{"stp_state":%s,"interfaces":[' "$stp"
	if command -v iw >/dev/null 2>&1; then
		for ifname in $(iw dev 2>/dev/null | awk '/Interface /{i=$2} /type mesh point/{print i}'); do
			estab="$(iw dev "$ifname" station dump 2>/dev/null | grep -c 'ESTAB' || printf '0')"
			case "$estab" in ''|*[!0-9]*) estab=0 ;; esac
			printf '%s{"ifname":%s,"estab_peers":%s}' "$sep" "$(mm_json_escape "$ifname")" "$estab"
			sep=","
		done
	fi
	printf ']}'
}
