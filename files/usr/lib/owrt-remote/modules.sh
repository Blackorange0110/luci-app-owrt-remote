#!/bin/sh
# Modular capability registry for OWRT Hub router agent (BusyBox ash).
# Optional integrations (Xray, Podkop, Tailscale, Reverse SSH, Safety Guard)
# are never required for the Core package.

OWRT_ALL_MODULES="core health backup guard tunnel_xray reverse_ssh tailscale podkop mac mesh"

module_configured_list() {
	local list
	list="$(uci -q get owrtremote.main.modules_enabled 2>/dev/null || true)"
	if [ -z "$list" ]; then
		# Legacy compatibility: if vps_host/hub_url is already set, keep tunnel_xray active.
		if [ -n "$(uci -q get owrtremote.main.vps_host 2>/dev/null || true)" ] || [ -n "$(uci -q get owrtremote.main.hub_url 2>/dev/null || true)" ]; then
			printf 'core health backup tunnel_xray'
		else
			printf 'core health backup'
		fi
		return 0
	fi
	printf '%s' "$list"
}

module_enabled() {
	local mod="$1" list
	[ "$mod" = "core" ] && return 0
	list=" $(module_configured_list) "
	case "$list" in
		*" $mod "*) return 0 ;;
		*) return 1 ;;
	esac
}

module_available() {
	case "$1" in
		core|health|backup|reverse_ssh|mac) return 0 ;;
		guard)
			[ -r /usr/lib/owrt-remote/guard.sh ] || [ -x /usr/sbin/safety-guard ] || [ -x /etc/init.d/safety-guard ]
			;;
		tunnel_xray)
			[ -x /tmp/owrt-xray/xray ] || [ -x /usr/bin/xray ] || command -v xray >/dev/null 2>&1 || [ -n "$(uci -q get owrtremote.main.vps_host 2>/dev/null || true)" ]
			;;
		tailscale)
			command -v tailscale >/dev/null 2>&1 || [ -x /etc/init.d/tailscale ]
			;;
		podkop)
			[ -x /etc/init.d/podkop ] || command -v podkop >/dev/null 2>&1
			;;
		mesh)
			command -v iw >/dev/null 2>&1 && iw dev 2>/dev/null | grep -q 'type mesh point'
			;;
		*) return 1 ;;
	esac
}

modules_status_json() {
	local sep="" mod en av
	printf '{'
	for mod in $OWRT_ALL_MODULES; do
		if module_enabled "$mod"; then en=true; else en=false; fi
		if module_available "$mod"; then av=true; else av=false; fi
		printf '%s"%s":{"enabled":%s,"available":%s}' "$sep" "$mod" "$en" "$av"
		sep=","
	done
	printf '}'
}
