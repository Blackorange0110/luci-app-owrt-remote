#!/bin/sh
# =============================================================================
# OWRT Hub — единый установщик серверной части (2.0.2, ветка 201-2)
#
#   Один вход: установка + конфигуратор + префлайт портов + HTTPS.
#   Реализует ТЗ "кастомные порты и выбор reverse-proxy" (PORT-CONFIG-DEV-SPEC):
#     - /etc/owrt-remote/hub.env — единый источник правды по портам и режимам;
#     - режимы TLS: managed | sni-mux | external | none;
#     - кастомные порты веб-панели, Xray и Reverse TLS;
#     - переиспользование чужого бинарника Xray (XRAY_MODE=reuse);
#     - префлайт занятых портов до записи конфигов;
#     - сниппет для внешнего reverse-proxy (X-Forwarded-For перезаписывается);
#     - Reality-ключи для sni-mux генерируются автоматически;
#     - камуфляжный сайт для sni-mux разворачивается из camouflage/.
#
#   Публичный репозиторий (откуда качаются артефакты Hub):
#     https://github.com/Blackorange0110/luci-app-owrt-remote
#
#   Быстрый старт (интерактивно):
#     curl -fsSL "https://raw.githubusercontent.com/Blackorange0110/luci-app-owrt-remote/main/vps/install.sh" | sudo sh -s -- install
#
#   Неинтерактивно (всё из переменных окружения / hub.env):
#     sudo env \
#       OWRT_REMOTE_DOMAIN=hub.example.com \
#       OWRT_REMOTE_TLS_MODE=sni-mux \
#       OWRT_REMOTE_CAMO_DOMAIN=camouflage.example.com \
#       HUB_PASSWORD='...' \
#       HUB_CONFIRM=1 \
#       sh install.sh install
#
#   Подкоманды:
#     install     полная установка Hub (по умолчанию)
#     configure   перезаписать /etc/owrt-remote/hub.env (мастер или env)
#     preflight   только проверка портов выбранного режима
#
#   vps/install-vps.sh остаётся совместимым именем для старых команд и
#   вызывает этот файл; второй установки в репозитории нет.
# =============================================================================

set -u

APP_NAME="OWRT Hub"
INSTALLER_VERSION="201-2"
RAW_BASE="${RAW_URL:-https://raw.githubusercontent.com/Blackorange0110/luci-app-owrt-remote/main}"
XRAY_INSTALL_SCRIPT_URL="${XRAY_INSTALL_SCRIPT_URL:-https://github.com/XTLS/Xray-install/raw/main/install-release.sh}"
STATE_DIR="${OWRT_REMOTE_STATE_DIR:-/var/lib/owrt-remote}"
HUB_ENV="/etc/owrt-remote/hub.env"
HUB_DIR="/opt/owrt-remote"

# ---- Учётные данные панели (первый вход) -----------------------------------
HUB_LOGIN="${HUB_LOGIN:-admin}"
HUB_PASSWORD="${HUB_PASSWORD:-}"
RESET_LOGIN="${RESET_LOGIN:-1}"
HUB_CONFIRM="${HUB_CONFIRM:-0}"
# AUTO_HTTPS=0 оставляет панель на HTTP и печатает ручную команду HTTPS.
AUTO_HTTPS="${AUTO_HTTPS:-1}"

if [ "$(id -u)" -eq 0 ]; then SUDO=""; else SUDO="sudo"; fi

info() { printf '%s\n' "$*"; }
warn() { printf 'WARN: %s\n' "$*" >&2; }
die()  { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

apt_get() {
	if ! command -v apt-get >/dev/null 2>&1; then
		die "поддерживается Ubuntu/Debian с apt-get"
	fi
	$SUDO apt-get -o DPkg::Lock::Timeout=300 "$@"
}

need_cmd() { command -v "$1" >/dev/null 2>&1 || die "не найдена команда: $1"; }

detect_public_vps_host() {
	if command -v curl >/dev/null 2>&1; then
		host="$(curl -4fsS --max-time 5 https://api.ipify.org 2>/dev/null || true)"
		if [ -n "$host" ]; then
			printf '%s\n' "$host"
			return
		fi
	fi
	hostname -I 2>/dev/null | awk '{print $1}'
}

xray_binary_path() {
	command -v xray 2>/dev/null || command -v /usr/local/bin/xray 2>/dev/null || command -v /usr/bin/xray 2>/dev/null || true
}

# ---- 1. hub.env: единый источник правды ------------------------------------
load_env_file() {
	[ -r "$HUB_ENV" ] || return 0
	# shellcheck disable=SC1090
	. "$HUB_ENV"
}

apply_mode_defaults() {
	# Дефолты подставляются по выбранному режиму, а не одним числом (ТЗ §5.5).
	case "${OWRT_REMOTE_TLS_MODE:-managed}" in
		managed)
			OWRT_REMOTE_XRAY_LISTEN_PORT="${OWRT_REMOTE_XRAY_LISTEN_PORT:-8445}"
			OWRT_REMOTE_VLESS_PUBLIC_PORT="${OWRT_REMOTE_VLESS_PUBLIC_PORT:-$OWRT_REMOTE_XRAY_LISTEN_PORT}"
			OWRT_REMOTE_HTTP_PORT="${OWRT_REMOTE_HTTP_PORT:-80}"
			OWRT_REMOTE_HTTPS_PORT="${OWRT_REMOTE_HTTPS_PORT:-443}"
			;;
		sni-mux)
			OWRT_REMOTE_XRAY_LISTEN_PORT="${OWRT_REMOTE_XRAY_LISTEN_PORT:-8443}"
			OWRT_REMOTE_VLESS_PUBLIC_PORT="${OWRT_REMOTE_VLESS_PUBLIC_PORT:-443}"
			OWRT_REMOTE_HTTP_PORT="${OWRT_REMOTE_HTTP_PORT:-80}"
			OWRT_REMOTE_HTTPS_PORT="${OWRT_REMOTE_HTTPS_PORT:-443}"
			OWRT_REMOTE_PANEL_TLS_PORT="${OWRT_REMOTE_PANEL_TLS_PORT:-8444}"
			OWRT_REMOTE_REALITY_CAMO_PORT="${OWRT_REMOTE_REALITY_CAMO_PORT:-9443}"
			OWRT_REMOTE_REALITY_TARGET="${OWRT_REMOTE_REALITY_TARGET:-127.0.0.1:$OWRT_REMOTE_REALITY_CAMO_PORT}"
			;;
		external)
			OWRT_REMOTE_XRAY_LISTEN_PORT="${OWRT_REMOTE_XRAY_LISTEN_PORT:-8447}"
			OWRT_REMOTE_VLESS_PUBLIC_PORT="${OWRT_REMOTE_VLESS_PUBLIC_PORT:-$OWRT_REMOTE_XRAY_LISTEN_PORT}"
			OWRT_REMOTE_HTTP_PORT="${OWRT_REMOTE_HTTP_PORT:-}"
			OWRT_REMOTE_HTTPS_PORT="${OWRT_REMOTE_HTTPS_PORT:-}"
			;;
		none)
			OWRT_REMOTE_XRAY_LISTEN_PORT="${OWRT_REMOTE_XRAY_LISTEN_PORT:-8445}"
			OWRT_REMOTE_VLESS_PUBLIC_PORT="${OWRT_REMOTE_VLESS_PUBLIC_PORT:-$OWRT_REMOTE_XRAY_LISTEN_PORT}"
			OWRT_REMOTE_HTTP_PORT="${OWRT_REMOTE_HTTP_PORT:-}"
			OWRT_REMOTE_HTTPS_PORT="${OWRT_REMOTE_HTTPS_PORT:-}"
			;;
		*) die "OWRT_REMOTE_TLS_MODE должен быть managed|sni-mux|external|none" ;;
	esac
	# Без TLS и без reverse-proxy панель обязана слушать не только loopback,
	# иначе она недоступна вообще.
	case "${OWRT_REMOTE_TLS_MODE}" in
		none) OWRT_REMOTE_BIND="${OWRT_REMOTE_BIND:-0.0.0.0}" ;;
		*)    OWRT_REMOTE_BIND="${OWRT_REMOTE_BIND:-127.0.0.1}" ;;
	esac
	OWRT_REMOTE_PORT="${OWRT_REMOTE_PORT:-8088}"
	# Xray reverse: наружу слушает только sni-mux (за nginx stream); в остальных
	# режимах роутеры звонят на слушатель напрямую, поэтому 0.0.0.0.
	case "${OWRT_REMOTE_TLS_MODE}" in
		sni-mux) OWRT_REMOTE_XRAY_LISTEN_HOST="${OWRT_REMOTE_XRAY_LISTEN_HOST:-127.0.0.1}" ;;
		*)       OWRT_REMOTE_XRAY_LISTEN_HOST="${OWRT_REMOTE_XRAY_LISTEN_HOST:-0.0.0.0}" ;;
	esac
	OWRT_REMOTE_XRAY_MODE="${OWRT_REMOTE_XRAY_MODE:-managed}"
	OWRT_REMOTE_XRAY_CONFIG="${OWRT_REMOTE_XRAY_CONFIG:-/etc/xray/owrt-remote.json}"
	OWRT_REMOTE_XRAY_SERVICE="${OWRT_REMOTE_XRAY_SERVICE:-owrt-remote-xray}"
	OWRT_REMOTE_REALITY_FINGERPRINT="${OWRT_REMOTE_REALITY_FINGERPRINT:-firefox}"
}

# HTTPS для managed/sni-mux терминируется nginx на стандартных портах: камуфляж
# и SNI-mux требуют публичные 80/443 (HTTP-01). Несовместимые значения ловим
# здесь, до записи конфигов, чтобы установка не «получилась наполовину».
check_tls_port_compatibility() {
	case "${OWRT_REMOTE_TLS_MODE}" in
		managed|sni-mux)
			[ "$OWRT_REMOTE_HTTP_PORT" = "80" ] || die "в режиме ${OWRT_REMOTE_TLS_MODE} HTTP-порт фиксирован (80): ACME HTTP-01 и редирект отдаёт nginx. Для нестандартных портов используйте OWRT_REMOTE_TLS_MODE=external или none."
			[ "$OWRT_REMOTE_HTTPS_PORT" = "443" ] || die "в режиме ${OWRT_REMOTE_TLS_MODE} HTTPS-порт фиксирован (443): TLS-терминатор и SNI-mux слушают 443. Для нестандартных портов используйте OWRT_REMOTE_TLS_MODE=external или none."
			;;
		*) ;;
	esac
	# Один и тот же порт не может обслуживать панель и Xray-слушатель.
	[ "$OWRT_REMOTE_PORT" != "$OWRT_REMOTE_XRAY_LISTEN_PORT" ] || die "OWRT_REMOTE_PORT и OWRT_REMOTE_XRAY_LISTEN_PORT совпадают: панель и Xray разделяют порт."
}

write_hub_env() {
	$SUDO mkdir -p /etc/owrt-remote
	$SUDO tee "$HUB_ENV" >/dev/null <<EOF
# OWRT Hub — единый конфиг установки (генерируется vps/install.sh $INSTALLER_VERSION)
# Этот файл читает systemd (EnvironmentFile=-/etc/owrt-remote/hub.env) и сам Hub.
# Правки здесь применяются после: sudo systemctl restart owrt-remote owrt-remote-xray

# Режим TLS: managed | sni-mux | external | none (только установщик)
OWRT_REMOTE_TLS_MODE=${OWRT_REMOTE_TLS_MODE}
OWRT_REMOTE_DOMAIN=${OWRT_REMOTE_DOMAIN:-}
OWRT_REMOTE_CAMO_DOMAIN=${OWRT_REMOTE_CAMO_DOMAIN:-}
OWRT_REMOTE_PUBLIC_URL=${OWRT_REMOTE_PUBLIC_URL:-}
OWRT_REMOTE_ACME_EMAIL=${OWRT_REMOTE_ACME_EMAIL:-}

# Веб-панель (Hub)
OWRT_REMOTE_BIND=${OWRT_REMOTE_BIND}
OWRT_REMOTE_PORT=${OWRT_REMOTE_PORT}
OWRT_REMOTE_STATE_DIR=${STATE_DIR}

# Xray reverse transport
OWRT_REMOTE_VLESS_PORT=${OWRT_REMOTE_VLESS_PUBLIC_PORT}
OWRT_REMOTE_XRAY_LISTEN_HOST=${OWRT_REMOTE_XRAY_LISTEN_HOST}
OWRT_REMOTE_XRAY_LISTEN_PORT=${OWRT_REMOTE_XRAY_LISTEN_PORT}
OWRT_REMOTE_XRAY_MODE=${OWRT_REMOTE_XRAY_MODE}
OWRT_REMOTE_XRAY_BIN=${OWRT_REMOTE_XRAY_BIN:-}
OWRT_REMOTE_XRAY_CONFIG=${OWRT_REMOTE_XRAY_CONFIG}
OWRT_REMOTE_XRAY_SERVICE=${OWRT_REMOTE_XRAY_SERVICE}

# Reality (sni-mux)
OWRT_REMOTE_REALITY_SNI=${OWRT_REMOTE_REALITY_SNI:-}
OWRT_REMOTE_REALITY_PRIVATE_KEY=${OWRT_REMOTE_REALITY_PRIVATE_KEY:-}
OWRT_REMOTE_REALITY_PUBLIC_KEY=${OWRT_REMOTE_REALITY_PUBLIC_KEY:-}
OWRT_REMOTE_REALITY_SHORT_ID=${OWRT_REMOTE_REALITY_SHORT_ID:-}
OWRT_REMOTE_REALITY_FINGERPRINT=${OWRT_REMOTE_REALITY_FINGERPRINT:-firefox}
OWRT_REMOTE_REALITY_TARGET=${OWRT_REMOTE_REALITY_TARGET:-}
OWRT_REMOTE_REALITY_CAMO_PORT=${OWRT_REMOTE_REALITY_CAMO_PORT:-9443}

# HTTP/HTTPS (managed/sni-mux, nginx)
OWRT_REMOTE_HTTP_PORT=${OWRT_REMOTE_HTTP_PORT:-}
OWRT_REMOTE_HTTPS_PORT=${OWRT_REMOTE_HTTPS_PORT:-}
OWRT_REMOTE_PANEL_TLS_PORT=${OWRT_REMOTE_PANEL_TLS_PORT:-8444}

# external: готовый сертификат reverse-туннеля от вашего reverse-proxy
OWRT_REMOTE_REVERSE_TLS_CERT=${OWRT_REMOTE_REVERSE_TLS_CERT:-}
OWRT_REMOTE_REVERSE_TLS_KEY=${OWRT_REMOTE_REVERSE_TLS_KEY:-}
OWRT_REMOTE_REVERSE_TLS_SERVER_NAME=${OWRT_REMOTE_REVERSE_TLS_SERVER_NAME:-}
EOF
	$SUDO chmod 600 "$HUB_ENV"
	info "Записан $HUB_ENV"
}

# ---- 2. Префлайт портов -----------------------------------------------------
port_conflict() { # port_conflict <port> — вернуть 0 если занят чужой службой
	port="$1"
	if command -v ss >/dev/null 2>&1; then
		if $SUDO ss -Hln 2>/dev/null | awk '{print $4}' | grep -Eq "[:.]${port}$"; then
			return 0
		fi
	elif command -v lsof >/dev/null 2>&1; then
		if $SUDO lsof -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
			return 0
		fi
	fi
	return 1
}

check_port() { # check_port <port> <назначение> — прервать при конфликте
	port="$1"; purpose="$2"
	[ -n "$port" ] || return 0
	port_conflict "$port" || return 0
	die "порт $port занят другой службой (нужен для: $purpose). Выбери свободный порт в hub.env."
}

preflight() {
	check_tls_port_compatibility
	case "${OWRT_REMOTE_TLS_MODE:-managed}" in
		managed|sni-mux)
			check_port "$OWRT_REMOTE_HTTP_PORT" "ACME/HTTP"
			check_port "$OWRT_REMOTE_HTTPS_PORT" "публичный HTTPS"
			;;
		external|none) ;;
	esac
	check_port "$OWRT_REMOTE_XRAY_LISTEN_PORT" "слушатель Xray reverse"
	if [ "$OWRT_REMOTE_TLS_MODE" = "sni-mux" ]; then
		check_port "$OWRT_REMOTE_PANEL_TLS_PORT" "loopback TLS-терминатор панели"
		check_port "$OWRT_REMOTE_REALITY_CAMO_PORT" "камуфляжный сайт Reality"
	fi
	info "Префлайт портов: OK (режим ${OWRT_REMOTE_TLS_MODE})"
}

# ---- 3. Мастер configure ----------------------------------------------------
prompt() { # prompt <подсказка> <default> — читает с tty, иначе default
	label="$1"; default="$2"
	if [ -r /dev/tty ] && [ -w /dev/tty ]; then
		printf '%s [%s]: ' "$label" "$default" >/dev/tty
		IFS= read -r value </dev/tty || value=""
		[ -n "$value" ] || value="$default"
	else
		value="$default"
	fi
	printf '%s\n' "$value"
}

configure_wizard() {
	if [ "$HUB_CONFIRM" = "1" ]; then
		info "Неинтерактивный режим (HUB_CONFIRM=1): беру значения из env/hub.env."
	else
		info "Мастер настройки Hub (Enter = значение по умолчанию)."
		OWRT_REMOTE_TLS_MODE="$(prompt 'TLS-режим (managed/sni-mux/external/none)' "${OWRT_REMOTE_TLS_MODE:-managed}")"
		detected_host="$(detect_public_vps_host)"
		OWRT_REMOTE_DOMAIN="$(prompt 'Домен или IP панели' "${OWRT_REMOTE_DOMAIN:-$detected_host}")"
		case "$OWRT_REMOTE_TLS_MODE" in
			sni-mux)
				OWRT_REMOTE_CAMO_DOMAIN="$(prompt 'Домен камуфляжа (Reality selfSNI)' "${OWRT_REMOTE_CAMO_DOMAIN:-}")"
				;;
		esac
		OWRT_REMOTE_PORT="$(prompt 'Порт веб-панели' "${OWRT_REMOTE_PORT:-8088}")"
		OWRT_REMOTE_XRAY_LISTEN_PORT="$(prompt 'Порт слушателя Xray' "${OWRT_REMOTE_XRAY_LISTEN_PORT:-8445}")"
		OWRT_REMOTE_VLESS_PUBLIC_PORT="$(prompt 'Порт, который агент набирает (vps_port)' "${OWRT_REMOTE_VLESS_PUBLIC_PORT:-$OWRT_REMOTE_XRAY_LISTEN_PORT}")"
	fi
	# Пересчитать дефолты после возможной смены режима мастером.
	apply_mode_defaults
}

# ---- 4. Базовые компоненты --------------------------------------------------
install_packages() {
	apt_get update
	apt_get install -y curl wget unzip python3 python3-venv openssh-client ca-certificates ufw openssl
}

# ---- 5. Xray ---------------------------------------------------------------
install_xray() {
	case "$OWRT_REMOTE_XRAY_MODE" in
		reuse)
			bin="${OWRT_REMOTE_XRAY_BIN:-$(xray_binary_path)}"
			[ -n "$bin" ] || die "OWRT_REMOTE_XRAY_MODE=reuse, но бинарник Xray не найден. Укажи OWRT_REMOTE_XRAY_BIN."
			[ -x "$bin" ] || die "бинарник Xray не исполняемый: $bin"
			OWRT_REMOTE_XRAY_BIN="$bin"
			info "Переиспользую Xray: $bin"
			;;
		managed)
			if [ -z "$(xray_binary_path)" ]; then
				info "Ставлю Xray на VPS..."
				$SUDO bash -c "$(curl -fsSL "$XRAY_INSTALL_SCRIPT_URL")" @ install \
					|| warn "Xray не поставился автоматически; панель продолжит работу, Xray можно поставить позже."
			fi
			;;
		*) die "OWRT_REMOTE_XRAY_MODE должен быть managed|reuse" ;;
	esac
}

install_mobile_api() {
	# Extract the exact helper from the downloaded Hub rather than downloading
	# a second moving branch snapshot. Validate before an atomic replacement.
	if ! $SUDO python3 - /opt/owrt-remote/owrt-remote-hub.py /opt/owrt-remote/mobile_api.py <<'PY'
import ast
import base64
import hashlib
import os
from pathlib import Path
import re
import sys
import tempfile
import zlib

values = {}
for node in ast.parse(Path(sys.argv[1]).read_bytes()).body:
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        name = node.targets[0].id
        if name in {'HUB_MOBILE_API_SHA256', 'HUB_MOBILE_API_BUNDLE'}:
            values[name] = ast.literal_eval(node.value)
digest = values.get('HUB_MOBILE_API_SHA256')
bundle = values.get('HUB_MOBILE_API_BUNDLE')
if (not isinstance(digest, str) or not re.fullmatch('[a-f0-9]{64}', digest)
        or not isinstance(bundle, str) or len(bundle) > 262144):
    raise SystemExit('Hub has no validated native mobile API payload')
unpack = zlib.decompressobj()
data = unpack.decompress(base64.b64decode(bundle, validate=True), 131073)
if not unpack.eof or unpack.unused_data or not 1000 <= len(data) <= 131072:
    raise SystemExit('Invalid native mobile API payload size')
if hashlib.sha256(data).hexdigest() != digest:
    raise SystemExit('Native mobile API checksum mismatch')
compile(data, 'mobile_api.py', 'exec', dont_inherit=True)
target = Path(sys.argv[2])
fd, temporary = tempfile.mkstemp(prefix='.mobile-api-', dir=target.parent)
try:
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(temporary, 0o644)
    os.replace(temporary, target)
finally:
    Path(temporary).unlink(missing_ok=True)
print('Native mobile API installed: ' + digest)
PY
	then
		die "не удалось проверить и установить мобильный API Hub"
	fi
}

install_files() {
	cache_bust="$(date +%s)"
	$SUDO mkdir -p /opt/owrt-remote/static "$STATE_DIR" /etc/xray
	$SUDO wget -O /opt/owrt-remote/owrt-remote-hub.py "$RAW_BASE/vps/owrt-remote-hub.py?v=$cache_bust" || die "не удалось загрузить Hub"
	for component in hub_release.py hub_import.py hub_extensions.py hub_fleet_migration.py hub_fleet_api.py hub_fleet_driver.py hub_fleet_bootstrap.py update-public-key.pem log-maintenance.py router-models.json; do
		$SUDO wget -O "/opt/owrt-remote/$component" "$RAW_BASE/vps/$component?v=$cache_bust" || die "не удалось загрузить $component"
	done
	install_mobile_api
	$SUDO wget -O /opt/owrt-remote/owrt-remote-run.sh "$RAW_BASE/vps/owrt-remote-run.sh?v=$cache_bust"
	$SUDO wget -O /etc/systemd/system/owrt-remote.service "$RAW_BASE/vps/owrt-remote.service?v=$cache_bust"
	$SUDO wget -O /opt/owrt-remote/enable-https.sh "$RAW_BASE/vps/enable-https.sh?v=$cache_bust"
	$SUDO wget -O /opt/owrt-remote/static/favicon.ico "$RAW_BASE/vps/static/favicon.ico?v=$cache_bust"
	$SUDO wget -O /opt/owrt-remote/static/favicon-32.png "$RAW_BASE/vps/static/favicon-32.png?v=$cache_bust"
	$SUDO wget -O /opt/owrt-remote/static/favicon-192.png "$RAW_BASE/vps/static/favicon-192.png?v=$cache_bust"
	$SUDO wget -O /opt/owrt-remote/static/favicon-512.png "$RAW_BASE/vps/static/favicon-512.png?v=$cache_bust"
	$SUDO wget -O /opt/owrt-remote/static/apple-touch-icon.png "$RAW_BASE/vps/static/apple-touch-icon.png?v=$cache_bust"
	$SUDO chmod +x /opt/owrt-remote/owrt-remote-hub.py /opt/owrt-remote/owrt-remote-run.sh /opt/owrt-remote/enable-https.sh
}

install_python_deps() {
	info "Ставлю Python-модули Hub: Web Push и Passkey/WebAuthn..."
	if ! $SUDO python3 -m venv /opt/owrt-remote/venv; then
		warn "Не смог создать Python venv. Hub запустится, но Web Push и Passkey/WebAuthn могут не работать."
		return 0
	fi
	if ! $SUDO /opt/owrt-remote/venv/bin/python -m pip install --upgrade pip wheel >/dev/null; then
		warn "Не смог обновить pip внутри venv."
	fi
	if ! $SUDO /opt/owrt-remote/venv/bin/python -m pip install --upgrade pywebpush >/dev/null; then
		warn "Не смог поставить pywebpush. Проверь internet/DNS на VPS."
	fi
	if ! $SUDO /opt/owrt-remote/venv/bin/python -m pip install --upgrade fido2 >/dev/null; then
		warn "Не смог поставить fido2 для Passkey/WebAuthn. Проверь internet/DNS на VPS."
	fi
	if ! $SUDO /opt/owrt-remote/venv/bin/python -m pip install cryptography >/dev/null; then
		warn "Не смог поставить cryptography для сохранения SSH-паролей Web File Manager."
	fi
	if ! $SUDO /opt/owrt-remote/venv/bin/python - <<'PY' >/dev/null 2>&1
from pywebpush import webpush, WebPushException  # noqa: F401
from fido2.server import Fido2Server  # noqa: F401
PY
	then
		warn "Hub venv создался, но Web Push/Passkey модули не импортируются. Выполни: sudo /opt/owrt-remote/venv/bin/python -m pip install --upgrade pywebpush fido2"
	fi
}

install_log_limits() {
	info "Настраиваю ежедневную ротацию журналов и защиту диска..."
	if ! command -v logrotate >/dev/null 2>&1; then
		apt_get install -y logrotate || die "не удалось установить logrotate"
	fi
	maintenance_candidate="$(mktemp /tmp/owrt-log-maintenance.XXXXXX.py)" || die "не удалось создать временный файл"
	if ! curl -fsSL --max-time 120 -o "$maintenance_candidate" "$RAW_BASE/vps/log-maintenance.py?v=$(date +%s)"; then
		rm -f "$maintenance_candidate"
		die "не удалось загрузить обслуживание журналов"
	fi
	if ! $SUDO python3 "$maintenance_candidate" install; then
		rm -f "$maintenance_candidate"
		die "не удалось настроить обслуживание журналов; смотри причину выше"
	fi
	rm -f "$maintenance_candidate"
}

install_owrt_account() {
	if getent passwd owrt >/dev/null; then
		return
	fi
	getent group owrt >/dev/null || $SUDO groupadd --system owrt
	$SUDO useradd --system --gid owrt --home-dir /nonexistent \
		--no-create-home --shell /usr/sbin/nologin owrt
}

install_xray_service() {
	xray_bin="$(xray_binary_path)"
	[ -n "$xray_bin" ] || return 0
	getent group xray >/dev/null || $SUDO groupadd --system xray
	id -u xray >/dev/null 2>&1 || $SUDO useradd --system --gid xray --no-create-home --shell /usr/sbin/nologin xray
	$SUDO tee /opt/owrt-remote/prepare-xray-runtime.py >/dev/null <<'PY'
import grp
import json
import os
from pathlib import Path
import pwd
import tempfile

source = Path("/etc/xray/owrt-remote.json")
target = Path("/run/owrt-remote-xray/owrt-remote.json")
config = json.loads(source.read_bytes())
for inbound in config.get("inbounds", []):
    tls = inbound.get("streamSettings", {}).get("tlsSettings", {})
    for certificate in tls.get("certificates", []):
        for name in ("certificate", "key"):
            filename = certificate.pop(name + "File", None)
            if filename:
                certificate[name] = Path(filename).read_text(encoding="ascii").splitlines()

fd, temporary = tempfile.mkstemp(dir=target.parent)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as output:
        json.dump(config, output)
        os.fchown(output.fileno(), pwd.getpwnam("xray").pw_uid, grp.getgrnam("xray").gr_gid)
    os.replace(temporary, target)
finally:
    Path(temporary).unlink(missing_ok=True)
PY
	$SUDO tee "/etc/systemd/system/${OWRT_REMOTE_XRAY_SERVICE}.service" >/dev/null <<EOF
[Unit]
Description=OpenWrt Remote Xray Reverse
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
# Drop до не-root. Конфиг 0600 root копируется в /run root-ExecStartPre (+),
# процесс читает только свою private-копию под xray:xray.
User=xray
Group=xray
RuntimeDirectory=owrt-remote-xray
RuntimeDirectoryMode=0700
ExecStartPre=+/usr/bin/python3 /opt/owrt-remote/prepare-xray-runtime.py
ExecStart=$xray_bin run -config /run/owrt-remote-xray/owrt-remote.json
Restart=on-failure
RestartSec=3
# Все inbounds >1024, CAP_NET_BIND_SERVICE не нужен.
CapabilityBoundingSet=
AmbientCapabilities=
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
ProtectKernelLogs=yes
ProtectClock=yes
ProtectHostname=yes
RestrictRealtime=yes
LockPersonality=yes
RestrictSUIDSGID=yes
MemoryDenyWriteExecute=yes
RemoveIPC=yes
SystemCallArchitectures=native
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6

[Install]
WantedBy=multi-user.target
EOF
	$SUDO systemctl enable "$OWRT_REMOTE_XRAY_SERVICE" >/dev/null 2>&1 || true
}

# ---- 6. Reality-ключи и камуфляж (sni-mux) ---------------------------------
generate_reality_keys() {
	bin="$(xray_binary_path)"
	[ -n "$bin" ] || die "для Reality нужен бинарник Xray (xray x25519)"
	if [ -z "${OWRT_REMOTE_REALITY_PRIVATE_KEY:-}" ] || [ -z "${OWRT_REMOTE_REALITY_PUBLIC_KEY:-}" ]; then
		info "Генерирую пару ключей Reality (xray x25519)..."
		pair="$($SUDO "$bin" x25519 2>/dev/null || true)"
		OWRT_REMOTE_REALITY_PRIVATE_KEY="$(printf '%s\n' "$pair" | sed -n 's/^Private key: //p')"
		OWRT_REMOTE_REALITY_PUBLIC_KEY="$(printf '%s\n' "$pair" | sed -n 's/^Public key: //p')"
		[ -n "$OWRT_REMOTE_REALITY_PUBLIC_KEY" ] || die "не удалось сгенерировать Reality-ключи"
	fi
	[ -n "${OWRT_REMOTE_REALITY_SHORT_ID:-}" ] || OWRT_REMOTE_REALITY_SHORT_ID="$(openssl rand -hex 8)"
	OWRT_REMOTE_REALITY_SNI="${OWRT_REMOTE_REALITY_SNI:-$OWRT_REMOTE_CAMO_DOMAIN}"
	info "Reality: sni=$OWRT_REMOTE_REALITY_SNI shortId=$OWRT_REMOTE_REALITY_SHORT_ID"
}

# nginx для sni-mux отдаёт камуфляж из /var/www/owrt-remote-status
# (этот же путь использует vps/enable-https.sh); контент берём из camouflage/.
install_camouflage_site() {
	root="/var/www/owrt-remote-status"
	$SUDO mkdir -p "$root"
	cache_bust="$(date +%s)"
	for asset in index.html history.html robots.txt sitemap.xml 404.html favicon.svg favicon.ico; do
		if ! $SUDO wget -q -O "$root/$asset" "$RAW_BASE/camouflage/$asset?v=$cache_bust"; then
			warn "камуфляж: не удалось загрузить camouflage/$asset"
		fi
	done
	[ -s "$root/index.html" ] || die "камуфляж: не удалось развернуть camouflage/index.html"
	$SUDO chmod 644 "$root/index.html" "$root/history.html" "$root/robots.txt" "$root/sitemap.xml" "$root/404.html" 2>/dev/null || true
	info "Камуфляжный сайт развёрнут: $root"
}

# ---- 7. Режимы TLS ----------------------------------------------------------
# HTTPS для managed и sni-mux выполняет проверенный vps/enable-https.sh: он
# выпускает сертификат (включая IP-сертификаты), откатывает nginx при сбое и
# выставляет Reverse TLS (OWRT_REMOTE_REVERSE_TLS_*) для транспорта роутеров.
enable_https() {
	[ "$AUTO_HTTPS" = "1" ] || { warn "HTTPS пропущен: AUTO_HTTPS=0. Панель остаётся на http://${OWRT_REMOTE_BIND}:${OWRT_REMOTE_PORT}."; return 0; }
	[ -x /opt/owrt-remote/enable-https.sh ] || { warn "HTTPS пропущен: /opt/owrt-remote/enable-https.sh не найден"; return 0; }
	info "Включаю HTTPS/SSL (${OWRT_REMOTE_TLS_MODE})..."
	if ! $SUDO env RAW_URL="$RAW_BASE" /opt/owrt-remote/enable-https.sh "$OWRT_REMOTE_DOMAIN" "${OWRT_REMOTE_CAMO_DOMAIN:-}"; then
		warn "HTTPS не включился автоматически. Запусти вручную: sudo /opt/owrt-remote/enable-https.sh $OWRT_REMOTE_DOMAIN ${OWRT_REMOTE_CAMO_DOMAIN:-}"
		return 0
	fi
	HTTPS_OK=1
}

configure_external() {
	$SUDO mkdir -p /etc/owrt-remote
	$SUDO tee /etc/owrt-remote/reverse-proxy-snippet.conf >/dev/null <<EOF
# OWRT Hub: сниппет для внешнего reverse-proxy (NPM/nginx/caddy/traefik).
# X-Forwarded-For ПЕРЕЗАПИСЫВАЕТСЯ (не \$proxy_add_x_forwarded_for), иначе клиент
# подделает себе адрес. Для NPM в Docker см. ТЗ PORT-CONFIG-DEV-SPEC §5.3.
location / {
	proxy_pass http://127.0.0.1:${OWRT_REMOTE_PORT};
	proxy_http_version 1.1;
	proxy_set_header Host              \$host;
	proxy_set_header X-Real-IP         \$remote_addr;
	proxy_set_header X-Forwarded-For   \$remote_addr;
	proxy_set_header X-Forwarded-Proto https;
	proxy_set_header X-Forwarded-Host  \$host;
	proxy_set_header Upgrade           \$http_upgrade;
	proxy_set_header Connection        "upgrade";
	proxy_read_timeout 3600s;
	proxy_send_timeout 3600s;
}
EOF
	info "Сниппет для внешнего reverse-proxy записан: /etc/owrt-remote/reverse-proxy-snippet.conf"
	info "Скопируй его в свой NPM/caddy/traefik как upstream на 127.0.0.1:${OWRT_REMOTE_PORT}."
	info "Сертификат reverse-туннеля задаётся в hub.env: OWRT_REMOTE_REVERSE_TLS_CERT/KEY/SERVER_NAME."
}

# ---- 8. Firewall ------------------------------------------------------------
open_firewall() {
	command -v ufw >/dev/null 2>&1 || return 0
	case "${OWRT_REMOTE_TLS_MODE}" in
		managed|sni-mux)
			$SUDO ufw allow "${OWRT_REMOTE_HTTP_PORT}/tcp" >/dev/null 2>&1 || true
			$SUDO ufw allow "${OWRT_REMOTE_HTTPS_PORT}/tcp" >/dev/null 2>&1 || true
			;;
		external)
			# Веб наружу отдаёт внешний прокси; Xray reverse — публичный порт.
			$SUDO ufw allow "${OWRT_REMOTE_VLESS_PUBLIC_PORT}/tcp" >/dev/null 2>&1 || true
			;;
		none)
			$SUDO ufw allow "${OWRT_REMOTE_PORT}/tcp" >/dev/null 2>&1 || true
			;;
	esac
	# Фактический Reverse TLS порт определяется конфигом Hub. Правило ставится
	# независимо от Reality SNI: смешанный TLS+Reality Hub держит TLS-агентов.
	if [ -x "$HUB_DIR/owrt-remote-run.sh" ]; then
		case "${OWRT_REMOTE_TLS_MODE}" in
			managed|sni-mux|external)
				$SUDO "$HUB_DIR/owrt-remote-run.sh" reverse-firewall --apply || die "не удалось открыть фактический порт Reverse TLS Hub"
				;;
			*)
				$SUDO "$HUB_DIR/owrt-remote-run.sh" reverse-firewall --apply 2>/dev/null || warn "правило Reverse TLS не применено (режим ${OWRT_REMOTE_TLS_MODE}); проверь UFW вручную"
				;;
		esac
	fi
}

# ---- 9. Старт и проверка ----------------------------------------------------
start_hub() {
	$SUDO "$HUB_DIR/owrt-remote-run.sh" init >/tmp/owrt-remote-init.log 2>&1 || {
		cat /tmp/owrt-remote-init.log >&2
		die "не смог создать базу Hub"
	}
	if [ "$RESET_LOGIN" = "1" ]; then
		[ -n "$HUB_PASSWORD" ] || HUB_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')"
		$SUDO "$HUB_DIR/owrt-remote-run.sh" set-login --username "$HUB_LOGIN" --password "$HUB_PASSWORD" >/dev/null
	fi
	$SUDO systemctl daemon-reload
	$SUDO systemctl enable --now owrt-remote
	$SUDO systemctl restart owrt-remote
}

check_hub() {
	HUB_PORT80_OK=0
	i=1
	while [ "$i" -le 20 ]; do
		if curl -fsS --max-time 2 "http://127.0.0.1:${OWRT_REMOTE_PORT}/health" >/dev/null 2>&1; then
			case "${OWRT_REMOTE_TLS_MODE}" in
				managed|sni-mux)
					if curl -fsS --max-time 2 http://127.0.0.1/health >/dev/null 2>&1; then
						HUB_PORT80_OK=1
					fi
					;;
				*) ;;
			esac
			return 0
		fi
		sleep 1
		i=$((i + 1))
	done
	warn "Hub не ответил на http://127.0.0.1:${OWRT_REMOTE_PORT}/health"
	$SUDO systemctl status owrt-remote --no-pager -l || true
	$SUDO journalctl -u owrt-remote -n 80 --no-pager || true
	return 1
}

# ---- 10. Печать результата --------------------------------------------------
print_result() {
	info ""
	info "============================================================"
	info "$APP_NAME установлен ($INSTALLER_VERSION)"
	info "============================================================"
	info "Режим TLS: ${OWRT_REMOTE_TLS_MODE}"
	info "Конфиг:    $HUB_ENV"
	case "${OWRT_REMOTE_TLS_MODE}" in
		managed)   info "Панель: https://${OWRT_REMOTE_DOMAIN}/" ;;
		sni-mux)   info "Панель: https://${OWRT_REMOTE_DOMAIN}/  (камуфляж: ${OWRT_REMOTE_CAMO_DOMAIN})" ;;
		external)  info "Панель: через ваш reverse-proxy -> http://127.0.0.1:${OWRT_REMOTE_PORT}" ;;
		none)      info "Панель: http://${OWRT_REMOTE_BIND}:${OWRT_REMOTE_PORT}/" ;;
	esac
	info "Вход: $HUB_LOGIN / $HUB_PASSWORD"
	info "Проверка:"
	info "  sudo systemctl status owrt-remote --no-pager -l"
	info "  sudo ss -lntp | grep -E ':(${OWRT_REMOTE_PORT}|${OWRT_REMOTE_VLESS_PUBLIC_PORT}|${OWRT_REMOTE_HTTP_PORT}|${OWRT_REMOTE_HTTPS_PORT})'"
	info "  curl -sS http://127.0.0.1:${OWRT_REMOTE_PORT}/health"
	if [ "$OWRT_REMOTE_TLS_MODE" = "external" ]; then
		info "  cat /etc/owrt-remote/reverse-proxy-snippet.conf"
	fi
	if [ "${HTTPS_OK:-0}" != "1" ] && [ "$OWRT_REMOTE_TLS_MODE" != "none" ]; then
		info "Включить HTTPS вручную:"
		info "  sudo /opt/owrt-remote/enable-https.sh ${OWRT_REMOTE_DOMAIN} ${OWRT_REMOTE_CAMO_DOMAIN:-}"
	fi
	info "Firewall провайдера: ${OWRT_REMOTE_VLESS_PUBLIC_PORT}/tcp (Reverse TLS), ${OWRT_REMOTE_HTTP_PORT}/tcp, ${OWRT_REMOTE_HTTPS_PORT}/tcp"
	info "============================================================"
}

# ---- 11. Главные подкоманды ------------------------------------------------
require_new_installation() {
	if [ -e /opt/owrt-remote/owrt-remote-hub.py ] || [ -e "$STATE_DIR/hub.db" ]; then
		die "Hub уже установлен. Используйте обновление через панель; повторная установка не заменяет согласованный переход роутеров. Файлы не изменены."
	fi
}

do_preflight() {
	load_env_file
	apply_mode_defaults
	preflight
}

do_configure() {
	load_env_file
	configure_wizard
	preflight
	[ "$OWRT_REMOTE_TLS_MODE" = "sni-mux" ] && generate_reality_keys
	write_hub_env
	$SUDO systemctl daemon-reload 2>/dev/null || true
	info "Конфигурация обновлена. Перезапусти: sudo systemctl restart owrt-remote owrt-remote-xray"
}

do_install() {
	require_new_installation
	[ -z "$HUB_PASSWORD" ] || [ "${#HUB_PASSWORD}" -ge 12 ] || die 'HUB_PASSWORD должен содержать минимум 12 символов; файлы Hub не изменены'
	info "Ставлю $APP_NAME ($INSTALLER_VERSION)..."
	load_env_file
	configure_wizard
	preflight
	[ "$OWRT_REMOTE_TLS_MODE" = "sni-mux" ] && generate_reality_keys
	write_hub_env
	install_packages
	need_cmd curl
	need_cmd wget
	need_cmd python3
	install_xray
	install_files
	install_python_deps
	install_xray_service
	$SUDO systemctl daemon-reload
	# Hub поднимается ДО настройки TLS: enable-https.sh проверяет
	# http://127.0.0.1:<порт>/health и сам перезапускает службу.
	start_hub
	check_hub || die "Hub установлен, но сервис не поднялся. Лог выше."
	case "${OWRT_REMOTE_TLS_MODE}" in
		managed|sni-mux)
			[ "$OWRT_REMOTE_TLS_MODE" = "sni-mux" ] && install_camouflage_site
			enable_https
			;;
		external) configure_external ;;
		none) ;;
	esac
	# reverse-firewall читает /etc/xray/owrt-remote.json, который появляется
	# после первого старта Hub.
	open_firewall
	install_owrt_account
	install_log_limits
	print_result
}

case "${1:-install}" in
	install)   do_install ;;
	configure) do_configure ;;
	preflight) do_preflight ;;
	*) echo "Usage: $0 install|configure|preflight" >&2; exit 2 ;;
esac
