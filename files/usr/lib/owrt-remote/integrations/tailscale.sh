#!/bin/sh
# Optional Tailscale / Headscale integration module (strictly read-only).

tailscale_installed() {
	command -v tailscale >/dev/null 2>&1 || [ -x /etc/init.d/tailscale ]
}

tailscale_status_json() {
	local installed=false running=false autostart="null" backend="unknown" ts443=false
	if tailscale_installed; then
		installed=true
		pidof tailscaled >/dev/null 2>&1 && running=true
		if [ -x /etc/init.d/tailscale ]; then
			if /etc/init.d/tailscale enabled >/dev/null 2>&1; then
				autostart=true
			else
				autostart=false
			fi
			grep -q 'TS_FORCE_NOISE_443=true' /etc/init.d/tailscale 2>/dev/null && ts443=true
		fi
		if command -v tailscale >/dev/null 2>&1 && command -v jsonfilter >/dev/null 2>&1; then
			backend="$(tailscale status --json 2>/dev/null | jsonfilter -e '@.BackendState' 2>/dev/null || printf 'unknown')"
			[ -n "$backend" ] || backend="unknown"
		fi
	fi
	printf '{"installed":%s,"running":%s,"autostart":%s,"backend_state":"%s","ts_force_noise_443":%s}' \
		"$installed" "$running" "$autostart" "$backend" "$ts443"
}
