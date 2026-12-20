#!/bin/sh
# Optional Podkop integration module for OWRT Hub.
# Passive monitoring only: never stops sing-box, deletes rulesets, or restarts
# podkop during status/heartbeat collection.

podkop_installed() {
	[ -x /etc/init.d/podkop ] || command -v podkop >/dev/null 2>&1
}

podkop_singbox_running() {
	pidof sing-box >/dev/null 2>&1
}

podkop_has_direct_bug() {
	local cfg="/etc/sing-box/config.json"
	[ -r "$cfg" ] || return 2
	if command -v jq >/dev/null 2>&1; then
		jq -e '.route.rules[] | select(.outbound=="direct-out" and (.rule_set == null))' "$cfg" >/dev/null 2>&1
		return $?
	fi
	return 2
}

podkop_status_json() {
	local installed=false sb_up=false direct_bug="null" nft_ok="null" rec="ok"
	if podkop_installed; then
		installed=true
		podkop_singbox_running && sb_up=true
		if podkop_has_direct_bug; then
			direct_bug=true
			rec="direct_bug_detected: run 'owrt-remote podkop-heal' or clear /tmp/sing-box/rulesets and restart podkop"
		else
			case $? in
				1) direct_bug=false ;;
				*) direct_bug="null" ;;
			esac
		fi
		if command -v nft >/dev/null 2>&1; then
			if nft list tables 2>/dev/null | grep -qiE 'podkop|sing-box'; then
				nft_ok=true
			else
				nft_ok=false
			fi
		fi
		if [ "$sb_up" = "false" ] && [ "$rec" = "ok" ]; then
			rec="sing_box_stopped"
		fi
	else
		rec="not_installed"
	fi
	printf '{"installed":%s,"singbox_up":%s,"direct_bug":%s,"nft_present":%s,"recommendation":"%s"}' \
		"$installed" "$sb_up" "$direct_bug" "$nft_ok" "$rec"
}

podkop_heal() {
	# Explicit or policy-enabled remediation only.
	podkop_installed || { printf '{"ok":false,"error":"podkop_not_installed"}\n'; return 1; }
	[ -x /etc/init.d/podkop ] || { printf '{"ok":false,"error":"init_script_missing"}\n'; return 1; }
	/etc/init.d/podkop stop >/dev/null 2>&1 || true
	rm -rf /tmp/sing-box/rulesets
	/etc/init.d/podkop start >/dev/null 2>&1 || {
		printf '{"ok":false,"error":"podkop_start_failed"}\n'
		return 1
	}
	printf '{"ok":true,"action":"rulesets_cleared_and_restarted"}\n'
}
