#!/bin/sh
set -u

APP_NAME="OWRT Hub"
STATE_DIR="${OWRT_REMOTE_STATE_DIR:-/var/lib/owrt-remote}"
PURGE="${PURGE:-1}"
REMOVE_XRAY="${REMOVE_XRAY:-0}"
XRAY_REMOVE_SCRIPT_URL="${XRAY_REMOVE_SCRIPT_URL:-https://github.com/XTLS/Xray-install/raw/main/install-release.sh}"

if [ "$(id -u)" -eq 0 ]; then
	SUDO=""
else
	SUDO="sudo"
fi

info() {
	printf '%s\n' "$*"
}

warn() {
	printf 'WARN: %s\n' "$*" >&2
}

stop_service() {
	name="$1"
	if command -v systemctl >/dev/null 2>&1; then
		$SUDO systemctl stop "$name" >/dev/null 2>&1 || true
		$SUDO systemctl disable "$name" >/dev/null 2>&1 || true
	fi
}

remove_ufw_rule() {
	port="$1"
	if command -v ufw >/dev/null 2>&1; then
		$SUDO ufw --force delete allow "$port/tcp" >/dev/null 2>&1 || true
	fi
}

remove_xray_binary() {
	if [ "$REMOVE_XRAY" != "1" ]; then
		return
	fi
	if ! command -v curl >/dev/null 2>&1; then
		warn "curl не найден, Xray binary не удален"
		return
	fi
	info "Удаляю Xray binary через официальный installer..."
	$SUDO bash -c "$(curl -fsSL "$XRAY_REMOVE_SCRIPT_URL")" @ remove >/dev/null 2>&1 || true
}

# Установщик маскирует чужой xray.service симлинком на /dev/null, а оригинал
# кладёт копией в /etc/owrt-remote (D4). Каталог сейчас будет удалён целиком,
# поэтому копию возвращаем на место до rm -rf: иначе маска останется, а
# возвращать будет нечего (`systemctl unmask` удаляет только линк). Чью маску
# снимать, решает маркер установщика: без маркера юнит мог замаскировать
# админ, и тогда его нельзя трогать.
restore_foreign_xray_unit() {
	unit="/etc/systemd/system/xray.service"
	backup="/etc/owrt-remote/xray.service.foreign"
	marker="/etc/owrt-remote/xray.service.mask"
	[ -r "$marker" ] || return 0
	marked_unit="$(sed -n 's/^unit=//p' "$marker" 2>/dev/null | sed -n 1p)"
	have_copy="$(sed -n 's/^copy=//p' "$marker" 2>/dev/null | sed -n 1p)"
	[ -n "$marked_unit" ] && unit="$marked_unit"
	if [ -L "$unit" ] && [ "$(readlink "$unit" 2>/dev/null)" = "/dev/null" ]; then
		$SUDO rm -f "$unit" || { warn "не смог снять маску с $unit"; return 0; }
		if [ "$have_copy" = "1" ] && [ -s "$backup" ]; then
			$SUDO cp -f "$backup" "$unit" || { warn "не смог вернуть $unit из $backup"; return 0; }
			$SUDO chmod 644 "$unit" >/dev/null 2>&1 || true
			info "Возвращён прежний xray.service официального установщика (копия: $backup)."
		else
			info "Маска снята с $unit: маскировал этот установщик, файл юнита остаётся за пакетом Xray."
		fi
		info "  Автозапуск: sudo systemctl daemon-reload && sudo systemctl enable --now xray"
	else
		info "xray.service не замаскирован этим установщиком — маскировку не трогаю."
	fi
}

main() {
	info "Удаляю $APP_NAME с VPS..."

	stop_service owrt-remote
	stop_service owrt-remote-xray
	restore_foreign_xray_unit

	$SUDO rm -f /etc/systemd/system/owrt-remote.service
	$SUDO rm -f /etc/systemd/system/owrt-remote-xray.service
	$SUDO rm -rf /etc/systemd/system/owrt-remote.service.d
	$SUDO rm -f /etc/letsencrypt/renewal-hooks/deploy/owrt-remote-restart.sh
	$SUDO rm -f /etc/nginx/conf.d/owrt-remote-map.conf
	$SUDO rm -f /etc/nginx/conf.d/owrt-remote-status.conf
	$SUDO rm -f /etc/nginx/modules-enabled/99-owrt-remote-stream.conf
	# Устаревшие файлы прежних установщиков: если они остались, nginx получает
	# дубли (второй default_server, второй stream на 443, второй блок на 9443).
	$SUDO rm -f /etc/nginx/conf.d/owrt-remote.conf
	$SUDO rm -f /etc/nginx/stream.d/owrt-remote.conf
	$SUDO rm -f /etc/nginx/conf.d/status-camouflage.conf
	$SUDO rmdir /etc/nginx/stream.d >/dev/null 2>&1 || true
	$SUDO rm -f /etc/nginx/sites-enabled/owrt-remote
	$SUDO rm -f /etc/nginx/sites-available/owrt-remote
	$SUDO rm -rf /opt/owrt-remote
	$SUDO rm -f /etc/xray/owrt-remote.json
	# hub.env переживал удаление и потом перетирал явное окружение следующей
	# установки (на живой VM переданный sni-mux превращался в managed из
	# файла). Остатки Hub в /etc/owrt-remote удаляются целиком.
	$SUDO rm -rf /etc/owrt-remote

	if [ "$PURGE" = "1" ]; then
		$SUDO rm -rf "$STATE_DIR"
	fi

	remove_ufw_rule 80
	remove_ufw_rule 443
	remove_ufw_rule 8088
	remove_ufw_rule 8443
	remove_ufw_rule 8445

	remove_xray_binary

	if command -v systemctl >/dev/null 2>&1; then
		$SUDO systemctl daemon-reload >/dev/null 2>&1 || true
		$SUDO systemctl reset-failed owrt-remote owrt-remote-xray >/dev/null 2>&1 || true
		$SUDO systemctl reload nginx >/dev/null 2>&1 || true
	fi

	info ""
	info "============================================================"
	info "$APP_NAME удален"
	info "============================================================"
	info "Удалено:"
	info "  /opt/owrt-remote"
	info "  /etc/systemd/system/owrt-remote.service"
	info "  /etc/systemd/system/owrt-remote-xray.service"
	info "  /etc/systemd/system/owrt-remote.service.d"
	info "  /etc/letsencrypt/renewal-hooks/deploy/owrt-remote-restart.sh"
	info "  /etc/nginx/conf.d/owrt-remote-map.conf"
	info "  /etc/nginx/conf.d/owrt-remote-status.conf"
	info "  /etc/nginx/modules-enabled/99-owrt-remote-stream.conf"
	info "  /etc/nginx/sites-enabled/owrt-remote"
	info "  /etc/nginx/sites-available/owrt-remote"
	info "  /etc/owrt-remote (hub.env)"
	info "  /etc/xray/owrt-remote.json"
	if [ "$PURGE" = "1" ]; then
		info "  $STATE_DIR"
	else
		info "Оставлено:"
		info "  $STATE_DIR"
	fi
	info ""
	info "Порты ufw закрыты: 80/tcp, 443/tcp, 8088/tcp, 8443/tcp, 8445/tcp"
	if [ "$REMOVE_XRAY" != "1" ]; then
		info "Xray binary не удалялся. Чтобы удалить и его: REMOVE_XRAY=1"
	fi
	info "============================================================"
}

main "$@"
