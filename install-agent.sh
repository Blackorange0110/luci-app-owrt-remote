#!/bin/sh
# =============================================================================
# OWRT Remote — инсталлер агента для конечного пользователя (Reality).
#
#   Запускать на роутере OpenWrt под root. Скрипт не содержит секретов:
#   все ключи/токены передаются через переменные окружения.
#
#   Публичный репозиторий:
#     https://github.com/Blackorange0110/luci-app-owrt-remote
#
#   Пример (одной строкой, значения выдают в панели Hub / оператор):
#     OWRT_ROUTER_ID=my-router \
#     OWRT_HUB_URL=https://hub.example.com \
#     OWRT_HUB_TOKEN=... \
#     OWRT_VPS_HOST=status.example.com \
#     OWRT_VLESS_UUID=... \
#     OWRT_SSH_VLESS_UUID=... \
#     OWRT_REALITY_PUBLIC_KEY=... \
#     OWRT_REALITY_SHORT_ID=... \
#     sh install-agent.sh
#
#   Требуемые переменные (Reality, по умолчанию):
#     OWRT_HUB_URL           — URL панели Hub (https://…)
#     OWRT_HUB_TOKEN         — токен агента (Bearer для /api/heartbeat)
#     OWRT_VPS_HOST          — хост VPS, куда идёт reverse-туннель
#     OWRT_VLESS_UUID        — VLESS UUID основного туннеля
#     OWRT_SSH_VLESS_UUID    — VLESS UUID SSH-туннеля
#     OWRT_REALITY_PUBLIC_KEY— публичный ключ Reality (X25519, base64url)
#     OWRT_REALITY_SHORT_ID  — shortId Reality
#
#   Необязательные:
#     OWRT_ROUTER_ID         — id роутера (по умолчанию hostname)
#     OWRT_ROUTER_NAME       — имя роутера (по умолчанию = id)
#     OWRT_PUBLIC_URL        — публичный URL Hub (по умолчанию = HUB_URL)
#     OWRT_VPS_PORT          — порт VPS (по умолчанию 443)
#     OWRT_REALITY_SERVER_NAME — SNI Reality (по умолчанию = VPS_HOST)
#     OWRT_REALITY_FINGERPRINT — fingerprint (по умолчанию firefox)
#     OWRT_REALITY_SPIDER_X    — spiderX (по умолчанию /)
#     OWRT_INSTALL_BASE        — базовый URL файлов (по умолчанию raw main)
# =============================================================================

set -eu

# ---- Параметры из окружения ------------------------------------------------
OWRT_INSTALL_BASE="${OWRT_INSTALL_BASE:-https://raw.githubusercontent.com/Blackorange0110/luci-app-owrt-remote/main}"

OWRT_ROUTER_ID="${OWRT_ROUTER_ID:-}"
OWRT_ROUTER_NAME="${OWRT_ROUTER_NAME:-}"
OWRT_HUB_URL="${OWRT_HUB_URL:-}"
OWRT_HUB_TOKEN="${OWRT_HUB_TOKEN:-}"
OWRT_PUBLIC_URL="${OWRT_PUBLIC_URL:-}"
OWRT_VPS_HOST="${OWRT_VPS_HOST:-}"
OWRT_VPS_PORT="${OWRT_VPS_PORT:-443}"
OWRT_VLESS_UUID="${OWRT_VLESS_UUID:-}"
OWRT_SSH_VLESS_UUID="${OWRT_SSH_VLESS_UUID:-}"
OWRT_TRANSPORT_SECURITY="${OWRT_TRANSPORT_SECURITY:-reality}"
OWRT_REALITY_SERVER_NAME="${OWRT_REALITY_SERVER_NAME:-}"
OWRT_REALITY_PUBLIC_KEY="${OWRT_REALITY_PUBLIC_KEY:-}"
OWRT_REALITY_SHORT_ID="${OWRT_REALITY_SHORT_ID:-}"
OWRT_REALITY_FINGERPRINT="${OWRT_REALITY_FINGERPRINT:-firefox}"
OWRT_REALITY_SPIDER_X="${OWRT_REALITY_SPIDER_X:-/}"

CONFIG_SECTION="owrtremote.main"

log()  { printf '%s\n' "$*"; }
warn() { printf '%s\n' "[warn] $*" >&2; }
die()  { printf '%s\n' "[error] $*" >&2; exit 1; }

require() { # require <value> <env-name>
	[ -n "$1" ] || die "нет обязательной переменной $2 (см. шапку скрипта)"
}

is_uuid() {
	printf '%s' "$1" | grep -Eq '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
}

# ---- 1. Проверки -----------------------------------------------------------
[ "$(id -u)" = 0 ] || die "запускай под root"
[ -r /etc/openwrt_release ] || die "это не OpenWrt (/etc/openwrt_release не найден)"
command -v uci >/dev/null 2>&1 || die "не найден uci"
command -v curl >/dev/null 2>&1 || die "не найден curl (установи пакет curl)"

require "$OWRT_HUB_URL" "OWRT_HUB_URL"
require "$OWRT_HUB_TOKEN" "OWRT_HUB_TOKEN"
require "$OWRT_VPS_HOST" "OWRT_VPS_HOST"
require "$OWRT_VLESS_UUID" "OWRT_VLESS_UUID"
require "$OWRT_SSH_VLESS_UUID" "OWRT_SSH_VLESS_UUID"

is_uuid "$OWRT_VLESS_UUID" || die "OWRT_VLESS_UUID не похож на UUID"
is_uuid "$OWRT_SSH_VLESS_UUID" || die "OWRT_SSH_VLESS_UUID не похож на UUID"

case "$OWRT_TRANSPORT_SECURITY" in
	reality)
		require "$OWRT_REALITY_PUBLIC_KEY" "OWRT_REALITY_PUBLIC_KEY"
		require "$OWRT_REALITY_SHORT_ID" "OWRT_REALITY_SHORT_ID"
		;;
	tls|none) ;;
	*) die "OWRT_TRANSPORT_SECURITY должен быть reality|tls|none" ;;
esac

[ -z "$OWRT_ROUTER_ID" ] && OWRT_ROUTER_ID="$(hostname 2>/dev/null || printf 'openwrt')"
[ -z "$OWRT_ROUTER_NAME" ] && OWRT_ROUTER_NAME="$OWRT_ROUTER_ID"
[ -z "$OWRT_PUBLIC_URL" ] && OWRT_PUBLIC_URL="$OWRT_HUB_URL"
[ -z "$OWRT_REALITY_SERVER_NAME" ] && OWRT_REALITY_SERVER_NAME="$OWRT_VPS_HOST"

log "== OWRT Remote agent installer =="
log "router_id  : $OWRT_ROUTER_ID"
log "hub_url    : $OWRT_HUB_URL"
log "vps_host   : $OWRT_VPS_HOST:$OWRT_VPS_PORT"
log "transport  : $OWRT_TRANSPORT_SECURITY"
log "install_base: $OWRT_INSTALL_BASE"

# ---- 2. Загрузка файлов агента --------------------------------------------
install_one() { # install_one <repo-path> <dest> <mode>
	src="$1"; dst="$2"; mode="$3"
	mkdir -p "$(dirname "$dst")"
	log "  fetch $src"
	tmp="$dst.tmp.$$"
	curl -fsSL --retry 3 --retry-delay 2 -o "$tmp" "$OWRT_INSTALL_BASE/$src" \
		|| die "не удалось скачать $OWRT_INSTALL_BASE/$src"
	chmod "$mode" "$tmp"
	mv -f "$tmp" "$dst"
}

log "-- загрузка файлов агента --"
while IFS='|' read -r src dst mode; do
	case "$src" in ''|'#'*) continue ;; esac
	install_one "$src" "$dst" "$mode"
done <<'MANIFEST'
_agent_v126/owrt-remote|/usr/sbin/owrt-remote|755
files/etc/init.d/owrt-remote|/etc/init.d/owrt-remote|755
files/etc/hotplug.d/iface/99-owrt-remote|/etc/hotplug.d/iface/99-owrt-remote|755
files/etc/owrt-remote/xray-trusted-catalog|/etc/owrt-remote/xray-trusted-catalog|644
files/etc/owrt-remote/xray-trusted-catalog.sig|/etc/owrt-remote/xray-trusted-catalog.sig|644
files/etc/owrt-remote/xray-update-public-key.pem|/etc/owrt-remote/xray-update-public-key.pem|644
files/usr/lib/owrt-remote/control.sh|/usr/lib/owrt-remote/control.sh|755
files/usr/lib/owrt-remote/tachyon.sh|/usr/lib/owrt-remote/tachyon.sh|755
files/usr/lib/owrt-remote/wan.sh|/usr/lib/owrt-remote/wan.sh|755
files/usr/lib/owrt-remote/verify-xray.sh|/usr/lib/owrt-remote/verify-xray.sh|755
files/usr/lib/owrt-remote/panel-download.sh|/usr/lib/owrt-remote/panel-download.sh|755
files/usr/lib/owrt-remote/panel-update.sh|/usr/lib/owrt-remote/panel-update.sh|755
files/usr/lib/owrt-remote/retire-logs.sh|/usr/lib/owrt-remote/retire-logs.sh|755
files/usr/share/luci/menu.d/luci-app-owrt-remote.json|/usr/share/luci/menu.d/luci-app-owrt-remote.json|644
files/usr/share/owrt-remote/panel-version|/usr/share/owrt-remote/panel-version|644
files/usr/share/rpcd/acl.d/luci-app-owrt-remote.json|/usr/share/rpcd/acl.d/luci-app-owrt-remote.json|644
files/www/cgi-bin/owrt-remote|/www/cgi-bin/owrt-remote|755
files/www/luci-static/resources/owrt_remote_effects.js|/www/luci-static/resources/owrt_remote_effects.js|644
files/www/luci-static/resources/owrt_remote_update.js|/www/luci-static/resources/owrt_remote_update.js|644
files/www/luci-static/resources/view/owrt_remote.js|/www/luci-static/resources/view/owrt_remote.js|644
MANIFEST

# ---- 3. Ключ панели (web.key) ---------------------------------------------
log "-- ключ панели web.key --"
mkdir -p /etc/owrt-remote
umask 077
if [ ! -s /etc/owrt-remote/web.key ]; then
	tmp="$(mktemp /etc/owrt-remote/.web.key.XXXXXX)"
	trap 'rm -f "$tmp"' EXIT
	dd if=/dev/urandom of="$tmp" bs=32 count=1 2>/dev/null
	[ "$(wc -c <"$tmp")" -eq 32 ] || die "не хватило случайных байт для web.key"
	key="$(sha256sum "$tmp")"; key="${key%% *}"
	printf '%s\n' "$key" >"$tmp"
	chmod 0600 "$tmp"
	mv -f "$tmp" /etc/owrt-remote/web.key
	trap - EXIT
fi
chmod 0600 /etc/owrt-remote/web.key

# ---- 4. Конфигурация UCI ---------------------------------------------------
log "-- конфигурация uci ($CONFIG_SECTION) --"
if ! uci -q get "$CONFIG_SECTION" >/dev/null 2>&1; then
	printf "config remote 'main'\n" > /etc/config/owrtremote
fi

uci_set() { uci set "$CONFIG_SECTION.$1=$2"; }

uci_set enabled '1'
uci_set router_id "$OWRT_ROUTER_ID"
uci_set router_name "$OWRT_ROUTER_NAME"
uci_set role 'node'
uci_set hub_url "$OWRT_HUB_URL"
uci_set hub_token "$OWRT_HUB_TOKEN"
uci_set public_url "$OWRT_PUBLIC_URL"
uci_set heartbeat_interval '30'
uci_set xray_bin '/usr/bin/xray'
uci_set xray_config '/etc/xray/owrt-remote-client.json'
uci_set vps_host "$OWRT_VPS_HOST"
uci_set vps_host_mode 'manual'
uci_set vps_port "$OWRT_VPS_PORT"
uci_set vless_uuid "$OWRT_VLESS_UUID"
uci_set ssh_vless_uuid "$OWRT_SSH_VLESS_UUID"
uci_set vless_encryption 'none'
uci_set vless_flow ''
uci_set reverse_tag 'reverse-in'
uci_set ssh_reverse_tag 'reverse-in-ssh'
uci_set admin_host '127.0.0.1'
uci_set admin_port '80'
uci_set ssh_host '127.0.0.1'
uci_set ssh_port '22'
uci_set wan_direct '0'
uci_set wan_interface 'wan'
uci_set transport_security "$OWRT_TRANSPORT_SECURITY"
uci_set tls_server_name "$OWRT_REALITY_SERVER_NAME"

case "$OWRT_TRANSPORT_SECURITY" in
	reality)
		uci_set reality_server_name "$OWRT_REALITY_SERVER_NAME"
		uci_set reality_public_key "$OWRT_REALITY_PUBLIC_KEY"
		uci_set reality_short_id "$OWRT_REALITY_SHORT_ID"
		uci_set reality_fingerprint "$OWRT_REALITY_FINGERPRINT"
		uci_set reality_spider_x "$OWRT_REALITY_SPIDER_X"
		;;
esac

uci commit owrtremote
chmod 0600 /etc/config/owrtremote 2>/dev/null || true

# ---- 5. Xray ---------------------------------------------------------------
log "-- установка xray (архитектура/пакет определяются автоматически) --"
owrt-remote prepare-xray

# ---- 6. Старт сервиса ------------------------------------------------------
log "-- старт сервиса --"
/etc/init.d/owrt-remote enable
/etc/init.d/owrt-remote restart

# ---- 7. Проверка -----------------------------------------------------------
log "-- проверка --"
sleep 3
owrt-remote status || warn "owrt-remote status завершился с ошибкой"
owrt-remote heartbeat || warn "первый heartbeat не прошёл (проверь hub_url/token и сеть)"

log ""
log "Готово. Открой Hub ($OWRT_HUB_URL) — роутер должен появиться онлайн."
log "Локально: LuCI > Services > OpenWrt Remote; статус: owrt-remote status."
