#!/bin/sh
# =============================================================================
# OWRT Remote — установщик агента для конечного пользователя (2.0.1-beta).
#
#   Запускать на роутере OpenWrt под root:
#
#     OWRT_HUB_TOKEN=<токен> OWRT_ROUTER_ID=<id> sh install-agent.sh
#
#   Что указывает конечный пользователь (выдаёт оператор / панель Hub):
#     OWRT_HUB_TOKEN   — токен агента для этого роутера (Bearer для /api/heartbeat).
#     OWRT_ROUTER_ID   — идентификатор роутера, под которым он заведён в Hub.
#                        Важно: токен привязан к id + vless_uuid в Hub, поэтому
#                        id обязан совпадать с тем, что зарегистрировал оператор.
#     OWRT_ROUTER_NAME — (необязательно) человекочитаемое имя для панели.
#                        По умолчанию = OWRT_ROUTER_ID.
#
#   Необязательные:
#     OWRT_HUB_URL      — URL панели Hub. По умолчанию https://mos-hub.example.com
#     OWRT_INSTALL_BASE — базовый URL файлов агента. По умолчанию публичный raw-репозиторий.
#     OWRT_CONFIG_URL   — прямой URL готового конфига (вывод /router/<id>/config),
#                         если оператор размещает его отдельно от Hub.
#     OWRT_CONFIG_FILE  — локальный файл с готовым конфигом (альтернатива URL).
#
#   Порядок работы:
#     1) скачивает файлы агента с публичного репозитория;
#     2) генерирует ключ локальной панели /etc/owrt-remote/web.key;
#     3) прописывает минимальный UCI-конфиг (hub_url, hub_token, id, имя);
#     4) получает полный конфиг туннеля (vless_uuid, ssh_vless_uuid, Reality
#        параметры, vps_host) с Hub через GET /api/agent/config (Bearer-токен)
#        и применяет его;
#     5) готовит Xray, включает и перезапускает сервис, шлёт первый heartbeat.
#
#   Скрипт не содержит секретов: все токены и ключи передаются переменными
#   окружения либо приходят из Hub. Публичный репозиторий:
#     https://github.com/Blackorange0110/luci-app-owrt-remote
# =============================================================================

set -eu

# ---- Параметры -------------------------------------------------------------
OWRT_HUB_URL="${OWRT_HUB_URL:-https://mos-hub.example.com}"
OWRT_INSTALL_BASE="${OWRT_INSTALL_BASE:-https://raw.githubusercontent.com/Blackorange0110/luci-app-owrt-remote/main}"

OWRT_HUB_TOKEN="${OWRT_HUB_TOKEN:-}"
OWRT_ROUTER_ID="${OWRT_ROUTER_ID:-}"
OWRT_ROUTER_NAME="${OWRT_ROUTER_NAME:-}"
OWRT_CONFIG_URL="${OWRT_CONFIG_URL:-}"
OWRT_CONFIG_FILE="${OWRT_CONFIG_FILE:-}"

CONFIG="owrtremote"
SECTION="main"

log()  { printf '%s\n' "$*"; }
warn() { printf '[warn] %s\n' "$*" >&2; }
die()  { printf '[error] %s\n' "$*" >&2; exit 1; }

# ---- Вспомогательные -------------------------------------------------------
slug() {
	printf '%s' "$1" \
		| tr '[:upper:]' '[:lower:]' \
		| sed 's/[^a-z0-9_-]/-/g; s/-\{2,\}/-/g; s/^-//; s/-$//'
}

uci_has_section() {
	uci -q get "$CONFIG.$SECTION" >/dev/null 2>&1
}

ensure_uci_section() {
	# Современный ucode-uci в OpenWrt 25.x создаёт именованную секцию только
	# через `uci set`; на старых версиях надёжнее сразу записать файл.
	if uci_has_section; then
		return 0
	fi
	if [ -e /etc/config/owrtremote ]; then
		uci set "$CONFIG.$SECTION=remote" >/dev/null 2>&1 || true
		if ! uci_has_section; then
			die "не удалось создать секцию $CONFIG.$SECTION"
		fi
	else
		printf "config remote 'main'\n" > /etc/config/owrtremote
	fi
}

uci_set() {
	uci set "$CONFIG.$SECTION.$1=$2"
}

# ---- 1. Проверки окружения -------------------------------------------------
[ "$(id -u)" = 0 ] || die "запускай под root"
[ -r /etc/openwrt_release ] || die "это не OpenWrt: /etc/openwrt_release не найден"
command -v uci >/dev/null 2>&1 || die "не найден uci"
command -v curl >/dev/null 2>&1 || die "не найден curl (установи пакет curl)"

[ -n "$OWRT_HUB_TOKEN" ] || die "нет OWRT_HUB_TOKEN (выдаёт оператор / панель Hub)"

[ -n "$OWRT_ROUTER_NAME" ] || OWRT_ROUTER_NAME="${OWRT_ROUTER_ID:-}"
[ -n "$OWRT_ROUTER_ID" ] || OWRT_ROUTER_ID="$(slug "$OWRT_ROUTER_NAME")"
[ -n "$OWRT_ROUTER_ID" ] || die "не удалось определить router_id"
[ -n "$OWRT_ROUTER_NAME" ] || OWRT_ROUTER_NAME="$OWRT_ROUTER_ID"

log "== OWRT Remote: установка агента =="
log "router_id : $OWRT_ROUTER_ID"
log "name      : $OWRT_ROUTER_NAME"
log "hub_url   : $OWRT_HUB_URL"
log "install   : $OWRT_INSTALL_BASE"

# ---- 2. Загрузка файлов агента ---------------------------------------------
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
files/usr/sbin/owrt-remote|/usr/sbin/owrt-remote|755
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

# ---- 3. Ключ локальной панели (web.key) ------------------------------------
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

# ---- 4. Минимальный UCI-конфиг ---------------------------------------------
# До выдачи полного конфига туннель намеренно выключен (enabled=0), чтобы
# сервис не крутил render-client вхолостую без vless_uuid.
log "-- базовый конфиг uci ($CONFIG.$SECTION) --"
ensure_uci_section

uci_set enabled '0'
uci_set router_id "$OWRT_ROUTER_ID"
uci_set router_name "$OWRT_ROUTER_NAME"
uci_set role 'node'
uci_set hub_url "$OWRT_HUB_URL"
uci_set hub_token "$OWRT_HUB_TOKEN"
uci_set heartbeat_interval '30'
uci_set xray_bin '/usr/bin/xray'
uci_set xray_config '/etc/xray/owrt-remote-client.json'
uci_set vps_host_mode 'auto'
uci commit "$CONFIG"

# ---- 5. Полный конфиг туннеля ----------------------------------------------
apply_config_script() { # apply_config_script <file>
	script="$1"
	# Полный конфиг из Hub выполняет: uci set (vless_uuid, ssh_vless_uuid,
	# reality_*, vps_host, enabled=1) -> uci commit -> render-client ->
	# /etc/init.d/owrt-remote enable -> restart -> heartbeat.
	log "-- подготовка Xray --"
	owrt-remote prepare-xray || warn "prepare-xray не прошёл; Xray можно доставить позже из панели"
	log "-- применение полного конфига --"
	sh "$script" || die "не удалось применить конфиг туннеля ($script)"
	return 0
}

config_file=""
config_tmp=""

if [ -n "$OWRT_CONFIG_FILE" ]; then
	[ -r "$OWRT_CONFIG_FILE" ] || die "OWRT_CONFIG_FILE не найден: $OWRT_CONFIG_FILE"
	config_file="$OWRT_CONFIG_FILE"
elif [ -n "$OWRT_CONFIG_URL" ]; then
	config_tmp="$(mktemp "${TMPDIR:-/tmp}/owrt-config.XXXXXX")"
	trap 'rm -f "$config_tmp"' EXIT
	log "-- загрузка конфига: $OWRT_CONFIG_URL --"
	curl -fsSL --retry 3 --retry-delay 2 -o "$config_tmp" "$OWRT_CONFIG_URL" \
		|| die "не удалось скачать конфиг с $OWRT_CONFIG_URL"
	config_file="$config_tmp"
else
	# Основной путь: Hub сам отдаёт конфиг роутеру по его Bearer-токену.
	config_tmp="$(mktemp "${TMPDIR:-/tmp}/owrt-config.XXXXXX")"
	trap 'rm -f "$config_tmp"' EXIT
	log "-- получение конфига с Hub --"
	if curl -fsSL --retry 3 --retry-delay 2 \
		-H "Authorization: Bearer $OWRT_HUB_TOKEN" \
		-o "$config_tmp" \
		"$OWRT_HUB_URL/api/agent/config"; then
		config_file="$config_tmp"
	else
		warn "Hub не вернул конфиг туннеля (эндпоинт /api/agent/config недоступен)"
		warn "файлы агента установлены; туннель заработает после того, как оператор применит конфиг через панель Hub"
		config_file=""
	fi
fi

if [ -n "$config_file" ]; then
	apply_config_script "$config_file"
fi

# ---- 6. Регистрация --------------------------------------------------------
log "-- heartbeat --"
if owrt-remote heartbeat; then
	log "Heartbeat: OK; роутер зарегистрирован в Hub."
else
	warn "первый heartbeat не прошёл (проверь hub_url/token, сеть и выдачу конфига)"
fi

log ""
log "Готово."
log "Панель Hub: $OWRT_HUB_URL"
log "Локально:   LuCI > Services > OpenWrt Remote; статус: owrt-remote status"
if [ -z "$config_file" ]; then
	log "Внимание: конфиг туннеля ещё не применён — свяжись с оператором."
fi
