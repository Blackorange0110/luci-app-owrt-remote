#!/bin/sh

set -eu

ROOT="${ROOT:-/}"
PURGE="${PURGE:-0}"

target_path() {
	printf '%s/%s' "${ROOT%/}" "$1"
}

rmf() {
	rm -f "$(target_path "$1")"
}

if [ -x "$(target_path etc/init.d/owrt-remote)" ]; then
	"$(target_path etc/init.d/owrt-remote)" stop >/dev/null 2>&1 || true
	"$(target_path etc/init.d/owrt-remote)" disable >/dev/null 2>&1 || true
fi

if [ -x "$(target_path etc/init.d/owrt-remote-logs)" ]; then
	"$(target_path etc/init.d/owrt-remote-logs)" stop >/dev/null 2>&1 || true
	"$(target_path etc/init.d/owrt-remote-logs)" disable >/dev/null 2>&1 || true
fi

rmf usr/sbin/owrt-remote
rmf usr/lib/owrt-remote/wan.sh
rmf usr/lib/owrt-remote/modules.sh
rmf usr/lib/owrt-remote/channels.sh
rmf usr/lib/owrt-remote/health.sh
rmf usr/lib/owrt-remote/backup.sh
rmf usr/lib/owrt-remote/guard.sh
rmf usr/lib/owrt-remote/mesh_and_mac.sh
rmf usr/lib/owrt-remote/integrations/podkop.sh
rmf usr/lib/owrt-remote/integrations/tailscale.sh
rmdir "$(target_path usr/lib/owrt-remote/integrations)" 2>/dev/null || true
rmf usr/lib/owrt-remote/control.sh
rmf usr/lib/owrt-remote/apply-config.sh
rmf usr/lib/owrt-remote/migration.sh
rmf usr/lib/owrt-remote/bootstrap.sh
rmf usr/lib/owrt-remote/verify-xray.sh
rmf usr/lib/owrt-remote/upgrade.sh
rmf usr/lib/owrt-remote/tachyon.sh
rmf usr/lib/owrt-remote/retire-logs.sh
rmf usr/lib/owrt-remote/panel-update.sh
rmf usr/lib/owrt-remote/panel-download.sh
rmf usr/lib/owrt-remote/logs.sh
rmf etc/init.d/owrt-remote-logs
rmf etc/init.d/owrt-remote-migration
rmf etc/hotplug.d/iface/99-owrt-remote
rmf lib/upgrade/keep.d/owrt-remote
rm -rf "$(target_path tmp/owrt-remote-logs)"
rm -rf "$(target_path tmp/owrt-remote-tachyon)"
rm -rf "$(target_path tmp/owrt-xray)"
rmdir "$(target_path usr/lib/owrt-remote)" 2>/dev/null || true
rmf etc/init.d/owrt-remote
rmf etc/owrt-remote/panel-update-public-key.pem
rmf etc/owrt-remote/xray-trusted-catalog
rmf etc/owrt-remote/xray-trusted-catalog.sig
rmf etc/owrt-remote/xray-update-public-key.pem
rmf usr/share/owrt-remote/panel-version
rmdir "$(target_path usr/share/owrt-remote)" 2>/dev/null || true
rmf www/cgi-bin/owrt-remote
rmf usr/lib/lua/luci/controller/owrt_remote.lua
rmf usr/share/luci/menu.d/luci-app-owrt-remote.json
rmf usr/share/rpcd/acl.d/luci-app-owrt-remote.json
rmf www/luci-static/resources/owrt_remote_effects.js
rmf www/luci-static/resources/owrt_remote_update.js
rmf www/luci-static/resources/view/owrt_remote.js

if [ "$PURGE" = "1" ]; then
	rmf etc/config/owrtremote
	rmf etc/owrt-remote/web.key
	rm -f "$(target_path etc/xray/owrt-remote-client.json)" 2>/dev/null || true
	rm -rf "$(target_path overlay/owrt-remote/xray-cache)" "$(target_path etc/owrt-remote/xray-cache)" "$(target_path etc/owrt-remote/control)" "$(target_path etc/owrt-remote/panel-update-backup)" 2>/dev/null || true
	rmdir "$(target_path etc/owrt-remote)" 2>/dev/null || true
fi

rm -rf "$(target_path tmp/luci-indexcache)" "$(target_path tmp/luci-modulecache)" "$(target_path tmp/luci-indexcache.)"* "$(target_path tmp/luci-modulecache.)"* 2>/dev/null || true

if [ -x "$(target_path etc/init.d/rpcd)" ]; then
	"$(target_path etc/init.d/rpcd)" restart >/dev/null 2>&1 || true
fi

if [ -x "$(target_path etc/init.d/uhttpd)" ]; then
	"$(target_path etc/init.d/uhttpd)" reload >/dev/null 2>&1 || "$(target_path etc/init.d/uhttpd)" restart >/dev/null 2>&1 || true
fi

printf '%s\n' "OpenWrt Remote удален."
if [ "$PURGE" != "1" ]; then
	printf '%s\n' "Конфиг и web key оставлены. Для полного удаления запусти с PURGE=1."
fi

