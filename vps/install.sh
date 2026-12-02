#!/bin/sh
# =============================================================================
# OWRT Hub — установщик серверной части (2.0.1-beta)
#
#   Единый скрипт: установка + конфигуратор + префлайт портов.
#   Реализует ТЗ "кастомные порты и выбор reverse-proxy" (PORT-CONFIG-DEV-SPEC):
#     - /etc/owrt-remote/hub.env — единый источник правды по портам и режимам;
#     - режимы TLS: managed | sni-mux | external | none;
#     - кастомные порты веб/HTTP/HTTPS/Xray;
#     - переиспользование чужого бинарника Xray (XRAY_MODE=reuse);
#     - префлайт занятых портов до записи конфигов;
#     - сниппет для внешнего reverse-proxy (X-Forwarded-For перезаписывается);
#     - Reality-ключи для sni-mux генерируются автоматически.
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
# =============================================================================

set -u

APP_NAME="OWRT Hub"
INSTALLER_VERSION="2.0.1-beta"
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
			;;
		none)
			OWRT_REMOTE_XRAY_LISTEN_PORT="${OWRT_REMOTE_XRAY_LISTEN_PORT:-8445}"
			OWRT_REMOTE_VLESS_PUBLIC_PORT="${OWRT_REMOTE_VLESS_PUBLIC_PORT:-$OWRT_REMOTE_XRAY_LISTEN_PORT}"
			;;
		*) die "OWRT_REMOTE_TLS_MODE должен быть managed|sni-mux|external|none" ;;
	esac
	OWRT_REMOTE_BIND="${OWRT_REMOTE_BIND:-127.0.0.1}"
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
	OWRT_REMOTE_TUNNEL_BASE="${OWRT_REMOTE_TUNNEL_BASE:-18080}"
	OWRT_REMOTE_TUNNEL_SSH_BASE="${OWRT_REMOTE_TUNNEL_SSH_BASE:-19080}"
	OWRT_REMOTE_REALITY_FINGERPRINT="${OWRT_REMOTE_REALITY_FINGERPRINT:-firefox}"
}

load_env_file
apply_mode_defaults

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

check_port() { # check_port <port> <назначение> <модальность> — прервать при конфликте
	port="$1"; purpose="$2"
	port_conflict "$port" || return 0
	die "порт $port занят другой службой (нужен для: $purpose). Выбери свободный порт в hub.env."
}

preflight() {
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
		OWRT_REMOTE_DOMAIN="$(prompt 'Домен панели' "${OWRT_REMOTE_DOMAIN:-}")"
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

write_hub_env() {
	$SUDO mkdir -p /etc/owrt-remote
	$SUDO tee "$HUB_ENV" >/dev/null <<EOF
# OWRT Hub — единый конфиг установки (генерируется install.sh $INSTALLER_VERSION)
# Режим TLS: managed | sni-mux | external | none
OWRT_REMOTE_TLS_MODE=${OWRT_REMOTE_TLS_MODE}
OWRT_REMOTE_DOMAIN=${OWRT_REMOTE_DOMAIN:-}
OWRT_REMOTE_CAMO_DOMAIN=${OWRT_REMOTE_CAMO_DOMAIN:-}
OWRT_REMOTE_PUBLIC_URL=${OWRT_REMOTE_PUBLIC_URL:-}
OWRT_REMOTE_ACME_EMAIL=${OWRT_REMOTE_ACME_EMAIL:-}

# Веб-панель
OWRT_REMOTE_BIND=${OWRT_REMOTE_BIND}
OWRT_REMOTE_PORT=${OWRT_REMOTE_PORT}

# Xray reverse transport
OWRT_REMOTE_XRAY_LISTEN_HOST=${OWRT_REMOTE_XRAY_LISTEN_HOST}
OWRT_REMOTE_XRAY_LISTEN_PORT=${OWRT_REMOTE_XRAY_LISTEN_PORT}
OWRT_REMOTE_VLESS_PUBLIC_PORT=${OWRT_REMOTE_VLESS_PUBLIC_PORT}
OWRT_REMOTE_XRAY_MODE=${OWRT_REMOTE_XRAY_MODE}
OWRT_REMOTE_XRAY_BIN=${OWRT_REMOTE_XRAY_BIN:-}
OWRT_REMOTE_XRAY_CONFIG=${OWRT_REMOTE_XRAY_CONFIG}
OWRT_REMOTE_XRAY_SERVICE=${OWRT_REMOTE_XRAY_SERVICE}

# Туннели (entry/ssh базы)
OWRT_REMOTE_TUNNEL_BASE=${OWRT_REMOTE_TUNNEL_BASE}
OWRT_REMOTE_TUNNEL_SSH_BASE=${OWRT_REMOTE_TUNNEL_SSH_BASE}

# Reality (sni-mux)
OWRT_REMOTE_REALITY_SNI=${OWRT_REMOTE_REALITY_SNI:-}
OWRT_REMOTE_REALITY_PRIVATE_KEY=${OWRT_REMOTE_REALITY_PRIVATE_KEY:-}
OWRT_REMOTE_REALITY_PUBLIC_KEY=${OWRT_REMOTE_REALITY_PUBLIC_KEY:-}
OWRT_REMOTE_REALITY_SHORT_ID=${OWRT_REMOTE_REALITY_SHORT_ID:-}
OWRT_REMOTE_REALITY_FINGERPRINT=${OWRT_REMOTE_REALITY_FINGERPRINT:-firefox}
OWRT_REMOTE_REALITY_TARGET=${OWRT_REMOTE_REALITY_TARGET:-}
OWRT_REMOTE_REALITY_CAMO_PORT=${OWRT_REMOTE_REALITY_CAMO_PORT:-9443}

# HTTP/HTTPS (managed/sni-mux)
OWRT_REMOTE_HTTP_PORT=${OWRT_REMOTE_HTTP_PORT:-80}
OWRT_REMOTE_HTTPS_PORT=${OWRT_REMOTE_HTTPS_PORT:-443}
OWRT_REMOTE_PANEL_TLS_PORT=${OWRT_REMOTE_PANEL_TLS_PORT:-8444}

# external: готовый сертификат reverse-туннеля
OWRT_REMOTE_REVERSE_TLS_CERT=${OWRT_REMOTE_REVERSE_TLS_CERT:-}
OWRT_REMOTE_REVERSE_TLS_KEY=${OWRT_REMOTE_REVERSE_TLS_KEY:-}
EOF
	$SUDO chmod 600 "$HUB_ENV"
	info "Записан $HUB_ENV"
}

write_systemd_dropins() {
	$SUDO mkdir -p /etc/systemd/system/owrt-remote.service.d
	$SUDO tee /etc/systemd/system/owrt-remote.service.d/hub-env.conf >/dev/null <<EOF
[Service]
Environment=OWRT_REMOTE_BIND=${OWRT_REMOTE_BIND}
Environment=OWRT_REMOTE_PORT=${OWRT_REMOTE_PORT}
Environment=OWRT_REMOTE_PUBLIC_URL=${OWRT_REMOTE_PUBLIC_URL:-}
Environment=OWRT_REMOTE_VLESS_PORT=${OWRT_REMOTE_VLESS_PUBLIC_PORT}
Environment=OWRT_REMOTE_XRAY_LISTEN_HOST=${OWRT_REMOTE_XRAY_LISTEN_HOST}
Environment=OWRT_REMOTE_XRAY_LISTEN_PORT=${OWRT_REMOTE_XRAY_LISTEN_PORT}
Environment=OWRT_REMOTE_TUNNEL_BASE=${OWRT_REMOTE_TUNNEL_BASE}
Environment=OWRT_REMOTE_TUNNEL_SSH_BASE=${OWRT_REMOTE_TUNNEL_SSH_BASE}
Environment=OWRT_REMOTE_REALITY_SNI=${OWRT_REMOTE_REALITY_SNI:-}
Environment=OWRT_REMOTE_REALITY_PRIVATE_KEY=${OWRT_REMOTE_REALITY_PRIVATE_KEY:-}
Environment=OWRT_REMOTE_REALITY_PUBLIC_KEY=${OWRT_REMOTE_REALITY_PUBLIC_KEY:-}
Environment=OWRT_REMOTE_REALITY_SHORT_ID=${OWRT_REMOTE_REALITY_SHORT_ID:-}
Environment=OWRT_REMOTE_REALITY_FINGERPRINT=${OWRT_REMOTE_REALITY_FINGERPRINT:-firefox}
Environment=OWRT_REMOTE_REALITY_TARGET=${OWRT_REMOTE_REALITY_TARGET:-}
Environment=OWRT_REMOTE_XRAY_CONFIG=${OWRT_REMOTE_XRAY_CONFIG}
Environment=OWRT_REMOTE_XRAY_SERVICE=${OWRT_REMOTE_XRAY_SERVICE}
Environment=OWRT_REMOTE_STATE_DIR=${STATE_DIR}
EOF
}

# ---- 4. Установка базовых компонентов --------------------------------------
install_packages() {
	apt_get update
	apt_get install -y curl wget unzip python3 python3-venv openssh-client ca-certificates ufw openssl
}

xray_binary_path() {
	command -v xray 2>/dev/null || command -v /usr/local/bin/xray 2>/dev/null || command -v /usr/bin/xray 2>/dev/null || true
}

install_xray() {
	case "$OWRT_REMOTE_XRAY_MODE" in
		reuse)
			bin="${OWRT_REMOTE_XRAY_BIN:-$(xray_binary_path)}"
			[ -n "$bin" ] || die "OWRT_REMOTE_XRAY_MODE=reuse, но бинарник Xray не найден. Укажи OWRT_REMOTE_XRAY_BIN."
			[ -x "$bin" ] || die "бинарник Xray не исполняемый: $bin"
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

install_files() {
	cache_bust="$(date +%s)"
	$SUDO mkdir -p "$HUB_DIR/static" "$STATE_DIR" /etc/xray
	$SUDO wget -O "$HUB_DIR/owrt-remote-hub.py" "$RAW_BASE/vps/owrt-remote-hub.py?v=$cache_bust" || die "не удалось загрузить Hub"
	$SUDO wget -O "$HUB_DIR/owrt-remote-run.sh" "$RAW_BASE/vps/owrt-remote-run.sh?v=$cache_bust"
	$SUDO wget -O /etc/systemd/system/owrt-remote.service "$RAW_BASE/vps/owrt-remote.service?v=$cache_bust"
	$SUDO wget -O "$HUB_DIR/static/favicon.ico" "$RAW_BASE/vps/static/favicon.ico?v=$cache_bust"
	$SUDO wget -O "$HUB_DIR/static/favicon-32.png" "$RAW_BASE/vps/static/favicon-32.png?v=$cache_bust"
	$SUDO wget -O "$HUB_DIR/static/favicon-192.png" "$RAW_BASE/vps/static/favicon-192.png?v=$cache_bust"
	$SUDO wget -O "$HUB_DIR/static/favicon-512.png" "$RAW_BASE/vps/static/favicon-512.png?v=$cache_bust"
	$SUDO wget -O "$HUB_DIR/static/apple-touch-icon.png" "$RAW_BASE/vps/static/apple-touch-icon.png?v=$cache_bust"
	$SUDO chmod +x "$HUB_DIR/owrt-remote-hub.py" "$HUB_DIR/owrt-remote-run.sh"
}

install_python_deps() {
	if ! $SUDO python3 -m venv "$HUB_DIR/venv"; then
		warn "Не смог создать Python venv. Hub запустится, но Web Push / Passkey могут не работать."
		return 0
	fi
	$SUDO "$HUB_DIR/venv/bin/python" -m pip install --upgrade pip wheel >/dev/null 2>&1 || true
	$SUDO "$HUB_DIR/venv/bin/python" -m pip install --upgrade pywebpush fido2 >/dev/null 2>&1 \
		|| warn "Не смог поставить pywebpush/fido2. Проверь internet/DNS на VPS."
}

# ---- 5. Xray-служба ---------------------------------------------------------
write_xray_service() {
	bin="$(xray_binary_path)"
	[ -n "$bin" ] || return 0
	$SUDO tee "/etc/systemd/system/${OWRT_REMOTE_XRAY_SERVICE}.service" >/dev/null <<EOF
[Unit]
Description=OpenWrt Remote Xray Reverse
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=$bin run -config $OWRT_REMOTE_XRAY_CONFIG
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
	$SUDO systemctl enable "$OWRT_REMOTE_XRAY_SERVICE" >/dev/null 2>&1 || true
}

# ---- 6. Генерация Reality-ключей (sni-mux) ---------------------------------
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

# ---- 7. Режимы TLS ----------------------------------------------------------
install_nginx() {
	if command -v nginx >/dev/null 2>&1; then
		return 0
	fi
	apt_get update
	policy_created=0
	if [ ! -e /usr/sbin/policy-rc.d ]; then
		$SUDO tee /usr/sbin/policy-rc.d >/dev/null <<'EOF'
#!/bin/sh
exit 101
EOF
		$SUDO chmod +x /usr/sbin/policy-rc.d
		policy_created=1
	fi
	if ! apt_get install -y nginx; then
		[ "$policy_created" = "1" ] && $SUDO rm -f /usr/sbin/policy-rc.d
		die "nginx не установился"
	fi
	[ "$policy_created" = "1" ] && $SUDO rm -f /usr/sbin/policy-rc.d
}

issue_certbot() { # issue_certbot <домен> — ставит certbot, выпускает LE, иначе selfsigned
	domain="$1"
	if command -v certbot >/dev/null 2>&1 && certbot --help all 2>/dev/null | grep -q -- '--ip-address'; then
		: # свежий certbot уже есть
	else
		apt_get update
		apt_get install -y snapd
		$SUDO systemctl enable --now snapd.socket >/dev/null 2>&1 || true
		$SUDO snap install --classic certbot >/dev/null 2>&1 || true
		$SUDO ln -sf /snap/bin/certbot /usr/bin/certbot
	fi
	webroot="$STATE_DIR/acme-webroot"
	$SUDO mkdir -p "$webroot/.well-known/acme-challenge"
	$SUDO chmod 755 "$STATE_DIR" "$webroot" "$webroot/.well-known" "$webroot/.well-known/acme-challenge" 2>/dev/null || true
	email_args=""
	[ -n "${OWRT_REMOTE_ACME_EMAIL:-}" ] && email_args="-m $OWRT_REMOTE_ACME_EMAIL" || email_args="--register-unsafely-without-email"
	# shellcheck disable=SC2086
	if $SUDO certbot certonly --non-interactive --agree-tos $email_args \
		--cert-name "$domain" --webroot --webroot-path "$webroot" -d "$domain" >/dev/null 2>&1; then
		ISSUED_CERT="/etc/letsencrypt/live/$domain/fullchain.pem"
		ISSUED_KEY="/etc/letsencrypt/live/$domain/privkey.pem"
		return 0
	fi
	warn "Let's Encrypt не выдал сертификат для $domain; генерирую самоподписанный."
	cert_dir="/etc/owrt-remote/selfsigned/$domain"
	$SUDO mkdir -p "$cert_dir"
	conf="/tmp/owrt-openssl-$$.cnf"
	cat >"$conf" <<EOF
[req]
distinguished_name = dn
x509_extensions = v3_req
prompt = no
[dn]
CN = $domain
[v3_req]
basicConstraints = CA:FALSE
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = @alt_names
[alt_names]
DNS.1 = $domain
EOF
	$SUDO openssl req -x509 -nodes -newkey rsa:2048 -sha256 -days 3650 \
		-keyout "$cert_dir/privkey.pem" -out "$cert_dir/fullchain.pem" -config "$conf" >/dev/null 2>&1 \
		|| { rm -f "$conf"; die "не удалось создать самоподписанный сертификат"; }
	rm -f "$conf"
	$SUDO chmod 600 "$cert_dir/privkey.pem"
	ISSUED_CERT="$cert_dir/fullchain.pem"
	ISSUED_KEY="$cert_dir/privkey.pem"
}

configure_managed() {
	domain="${OWRT_REMOTE_DOMAIN:-}"
	[ -n "$domain" ] || die "для managed нужен OWRT_REMOTE_DOMAIN"
	install_nginx
	issue_certbot "$domain"
	cert="$ISSUED_CERT"
	key="$ISSUED_KEY"
	$SUDO mkdir -p /etc/nginx/conf.d /etc/nginx/sites-available /etc/nginx/sites-enabled
	$SUDO tee /etc/nginx/sites-available/owrt-remote >/dev/null <<EOF
server {
	listen ${OWRT_REMOTE_HTTP_PORT} default_server;
	server_name $domain _;
	location /.well-known/acme-challenge/ { root $STATE_DIR/acme-webroot; }
	location / { return 301 https://$domain\$request_uri; }
}
server {
	listen ${OWRT_REMOTE_HTTPS_PORT} ssl;
	server_name $domain;
	ssl_certificate $cert;
	ssl_certificate_key $key;
	location / {
		proxy_pass http://127.0.0.1:${OWRT_REMOTE_PORT};
		proxy_http_version 1.1;
		proxy_set_header Host \$host;
		proxy_set_header X-Real-IP \$remote_addr;
		proxy_set_header X-Forwarded-For \$remote_addr;
		proxy_set_header X-Forwarded-Proto https;
		proxy_set_header Upgrade \$http_upgrade;
		proxy_set_header Connection "upgrade";
		proxy_read_timeout 3600s;
		proxy_send_timeout 3600s;
	}
}
EOF
	$SUDO ln -sf /etc/nginx/sites-available/owrt-remote /etc/nginx/sites-enabled/owrt-remote
	$SUDO rm -f /etc/nginx/sites-enabled/default /etc/nginx/sites-available/default
}

configure_sni_mux() {
	domain="${OWRT_REMOTE_DOMAIN:-}"
	camo="${OWRT_REMOTE_CAMO_DOMAIN:-}"
	[ -n "$domain" ] || die "для sni-mux нужен OWRT_REMOTE_DOMAIN"
	[ -n "$camo" ] || die "для sni-mux нужен OWRT_REMOTE_CAMO_DOMAIN"
	generate_reality_keys
	install_nginx

	# nginx stream SNI-mux на публичном HTTPS_PORT.
	$SUDO mkdir -p /etc/nginx/stream.d
	$SUDO tee /etc/nginx/stream.d/owrt-remote.conf >/dev/null <<EOF
stream {
	map \$ssl_preread_server_name \$owrt_backend {
		$camo 127.0.0.1:${OWRT_REMOTE_XRAY_LISTEN_PORT};
		$domain 127.0.0.1:${OWRT_REMOTE_PANEL_TLS_PORT};
		default 127.0.0.1:${OWRT_REMOTE_XRAY_LISTEN_PORT};
	}
	server {
		listen ${OWRT_REMOTE_HTTPS_PORT};
		listen [::]:${OWRT_REMOTE_HTTPS_PORT};
		proxy_pass \$owrt_backend;
		ssl_preread on;
	}
}
EOF

	# TLS-терминатор панели на loopback PANEL_TLS_PORT.
	issue_certbot "$domain"
	cert="$ISSUED_CERT"
	key="$ISSUED_KEY"
	$SUDO mkdir -p /etc/nginx/conf.d
	$SUDO tee /etc/nginx/conf.d/owrt-remote.conf >/dev/null <<EOF
server {
	listen 127.0.0.1:${OWRT_REMOTE_PANEL_TLS_PORT} ssl;
	server_name $domain;
	ssl_certificate $cert;
	ssl_certificate_key $key;
	location / {
		proxy_pass http://127.0.0.1:${OWRT_REMOTE_PORT};
		proxy_http_version 1.1;
		proxy_set_header Host \$host;
		proxy_set_header X-Real-IP \$remote_addr;
		proxy_set_header X-Forwarded-For \$remote_addr;
		proxy_set_header X-Forwarded-Proto https;
		proxy_set_header Upgrade \$http_upgrade;
		proxy_set_header Connection "upgrade";
		proxy_read_timeout 3600s;
		proxy_send_timeout 3600s;
	}
}
server {
	listen ${OWRT_REMOTE_HTTP_PORT};
	listen [::]:${OWRT_REMOTE_HTTP_PORT};
	server_name $domain;
	location /.well-known/acme-challenge/ { root $STATE_DIR/acme-webroot; }
	location / { return 301 https://$domain\$request_uri; }
}
EOF

	# Камуфляжный сайт на loopback CAMO_PORT.
	issue_certbot "$camo"
	camo_cert="$ISSUED_CERT"
	camo_key="$ISSUED_KEY"
	$SUDO mkdir -p "/var/www/$camo"
	$SUDO tee /etc/nginx/conf.d/status-camouflage.conf >/dev/null <<EOF
server {
	server_tokens off;
	server_name $camo;
	listen 127.0.0.1:${OWRT_REMOTE_REALITY_CAMO_PORT} ssl http2;
	listen [::1]:${OWRT_REMOTE_REALITY_CAMO_PORT} ssl http2;
	root /var/www/$camo;
	index index.html;
	ssl_certificate $camo_cert;
	ssl_certificate_key $camo_key;
	if (\$host !~* ^$(printf '%s' "$camo" | sed 's/\./\\\\./g')$) { return 444; }
	location = /robots.txt { default_type text/plain; }
	location = /sitemap.xml { default_type application/xml; }
	error_page 404 =404 /404.html;
}
EOF

	# Камуфляжный контент.
	$SUDO wget -q -O "/var/www/$camo/index.html" "$RAW_BASE/camouflage/index.html?v=$(date +%s)" 2>/dev/null || true
	$SUDO wget -q -O "/var/www/$camo/robots.txt" "$RAW_BASE/camouflage/robots.txt?v=$(date +%s)" 2>/dev/null || true
	$SUDO wget -q -O "/var/www/$camo/sitemap.xml" "$RAW_BASE/camouflage/sitemap.xml?v=$(date +%s)" 2>/dev/null || true
	$SUDO wget -q -O "/var/www/$camo/404.html" "$RAW_BASE/camouflage/404.html?v=$(date +%s)" 2>/dev/null || true
	$SUDO wget -q -O "/var/www/$camo/favicon.svg" "$RAW_BASE/camouflage/favicon.svg?v=$(date +%s)" 2>/dev/null || true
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
}

# ---- 9. Старт и проверка ----------------------------------------------------
start_hub() {
	$SUDO "$HUB_DIR/owrt-remote-run.sh" init >/tmp/owrt-remote-init.log 2>&1 || {
		cat /tmp/owrt-remote-init.log >&2
		die "не смог создать базу Hub"
	}
	if [ "$RESET_LOGIN" = "1" ]; then
		if [ -n "$HUB_PASSWORD" ]; then
			$SUDO "$HUB_DIR/owrt-remote-run.sh" set-login --username "$HUB_LOGIN" --password "$HUB_PASSWORD" >/dev/null 2>&1 || true
		else
			warn "HUB_PASSWORD не задан: используй \"sudo $HUB_DIR/owrt-remote-run.sh set-login --username $HUB_LOGIN --password '...'\" для установки пароля."
		fi
	fi
	$SUDO systemctl daemon-reload
	$SUDO systemctl enable --now owrt-remote
	$SUDO systemctl restart owrt-remote
}

check_hub() {
	i=1
	while [ "$i" -le 20 ]; do
		if curl -fsS --max-time 2 "http://127.0.0.1:${OWRT_REMOTE_PORT}/health" >/dev/null 2>&1; then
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
	info "Вход: $HUB_LOGIN / (пароль из HUB_PASSWORD)"
	info "Проверка:"
	info "  sudo systemctl status owrt-remote --no-pager -l"
	info "  curl -sS http://127.0.0.1:${OWRT_REMOTE_PORT}/health"
	if [ "$OWRT_REMOTE_TLS_MODE" = "external" ]; then
		info "  cat /etc/owrt-remote/reverse-proxy-snippet.conf"
	fi
	info "============================================================"
}

# ---- 11. Главные подкоманды ------------------------------------------------
do_preflight() {
	load_env_file
	apply_mode_defaults
	preflight
}

do_configure() {
	configure_wizard
	write_hub_env
	write_systemd_dropins
	$SUDO systemctl daemon-reload 2>/dev/null || true
	info "Конфигурация обновлена. Перезапусти: sudo systemctl restart owrt-remote owrt-remote-xray nginx"
}

do_install() {
	info "Ставлю $APP_NAME ($INSTALLER_VERSION)..."
	configure_wizard
	preflight
	write_hub_env
	write_systemd_dropins
	install_packages
	need_cmd curl
	need_cmd wget
	need_cmd python3
	install_xray
	install_files
	install_python_deps
	write_xray_service
	case "${OWRT_REMOTE_TLS_MODE}" in
		managed)   configure_managed ;;
		sni-mux)   configure_sni_mux ;;
		external)  configure_external ;;
		none)      ;;
	esac
	open_firewall
	$SUDO systemctl daemon-reload
	start_hub
	check_hub || die "Hub установлен, но сервис не поднялся. Лог выше."
	if [ "$OWRT_REMOTE_TLS_MODE" = "managed" ] || [ "$OWRT_REMOTE_TLS_MODE" = "sni-mux" ]; then
		$SUDO nginx -t
		$SUDO systemctl enable --now nginx >/dev/null 2>&1 || true
		$SUDO systemctl restart nginx
	fi
	print_result
}

case "${1:-install}" in
	install)   do_install ;;
	configure) do_configure ;;
	preflight) do_preflight ;;
	*) echo "Usage: $0 install|configure|preflight" >&2; exit 2 ;;
esac
