<#
.SYNOPSIS
    Универсальный мастер установки и обновления OWRT Hub (VPS и OpenWrt) из локального репозитория.
.DESCRIPTION
    Работает как в интерактивном режиме (с меню выбора номером и пояснениями на русском),
    так и в неинтерактивном режиме через параметры командной строки.
.EXAMPLE
    # Интерактивный мастер (рекомендуется):
    powershell -ExecutionPolicy Bypass -File .\scripts\install-from-local.ps1

    # CLI: установка/обновление VPS в Stealth-режиме (всё на 443 порту):
    powershell -ExecutionPolicy Bypass -File .\scripts\install-from-local.ps1 -Target vps -SshHost mos -Domain mos-hub.blackorange.uk -CamoDomain mos-status.blackorange.uk -TlsMode sni-mux

    # CLI: установка/обновление роутера OpenWrt:
    powershell -ExecutionPolicy Bypass -File .\scripts\install-from-local.ps1 -Target router -SshHost root@100.64.0.36
#>
param(
    [ValidateSet('', 'vps', 'router')]
    [string]$Target = '',

    [string]$SshHost = '',

    [switch]$ResetTestVps,
    [switch]$ResetRouter,

    # Параметры VPS
    [string]$Domain = '',
    [string]$CamoDomain = '',
    [ValidateSet('', 'external', 'managed', 'sni-mux', 'port8444', 'http')]
    [string]$TlsMode = '',
    [string]$HubPassword = '',
    [int]$HubPort = 8088,

    # Параметры роутера
    [switch]$InstallWol
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot

function Invoke-RemoteBash {
    param([string]$TargetHost, [string]$ScriptText)
    $lfScript = ($ScriptText -replace "`r`n", "`n")
    if (-not $lfScript.EndsWith("`n")) { $lfScript += "`n" }

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = 'ssh.exe'
    $psi.Arguments = "$TargetHost sh -s"
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.CreateNoWindow = $false

    $proc = [System.Diagnostics.Process]::Start($psi)
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $writer = New-Object System.IO.StreamWriter($proc.StandardInput.BaseStream, $utf8NoBom)
    $writer.Write($lfScript)
    $writer.Flush()
    $writer.Close()
    $proc.WaitForExit()
    if ($proc.ExitCode -ne 0) { throw "Удалённая команда на $TargetHost завершилась с кодом $($proc.ExitCode)" }
}

function Read-Choice {
    param([string]$Prompt, [string]$Default = '1')
    $val = Read-Host "$Prompt [$Default]"
    if ([string]::IsNullOrWhiteSpace($val)) { return $Default }
    return $val.Trim()
}

function Read-Required {
    param([string]$Prompt, [string]$Default = '')
    while ($true) {
        $suffix = if ($Default) { " [$Default]" } else { '' }
        $val = Read-Host "$Prompt$suffix"
        if ([string]::IsNullOrWhiteSpace($val)) {
            if ($Default) { return $Default }
            Write-Host "  Значение не может быть пустым." -ForegroundColor Yellow
            continue
        }
        return $val.Trim()
    }
}

# ---- Интерактивный мастер, если не переданы -Target / -SshHost ---------------
$interactive = ([string]::IsNullOrWhiteSpace($Target) -or [string]::IsNullOrWhiteSpace($SshHost))
if ($interactive) {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  OWRT Hub — мастер установки и обновления" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "Один сценарий для первичной установки и безопасного обновления" -ForegroundColor DarkGray
    Write-Host "с сохранением ваших настроек, ключей и базы роутеров." -ForegroundColor DarkGray
    Write-Host ""

    if ([string]::IsNullOrWhiteSpace($Target)) {
        Write-Host "Выберите, что нужно установить или обновить:" -ForegroundColor White
        Write-Host "  1. Сервер управления OWRT Hub (VPS) — установка или обновление"
        Write-Host "     Ставит/обновляет Hub, Xray, nginx, SSL и сайт-заглушку." -ForegroundColor DarkGray
        Write-Host "  2. Роутер OpenWrt — установка или обновление агента"
        Write-Host "     Ставит/обновляет агент, LuCI-панель и модули мониторинга." -ForegroundColor DarkGray
        Write-Host "  3. Полная переустановка VPS с нуля (удалит старые настройки!)"
        Write-Host "     Полная очистка /etc/owrt-remote и базы Hub перед установкой." -ForegroundColor DarkGray
        Write-Host "  4. Полная переустановка роутера с нуля (PURGE + установка)"
        Write-Host "     Удалит старые файлы и конфиги owrtremote, затем поставит заново." -ForegroundColor DarkGray
        Write-Host ""
        $pick = Read-Choice "Введите номер варианта (1-4)" "1"
        switch ($pick) {
            '1' { $Target = 'vps' }
            '2' { $Target = 'router' }
            '3' { $Target = 'vps'; $ResetTestVps = $true }
            '4' { $Target = 'router'; $ResetRouter = $true }
            default { throw "Неверный выбор '$pick'. Укажите номер от 1 до 4." }
        }
    }

    if ([string]::IsNullOrWhiteSpace($SshHost)) {
        Write-Host ""
        if ($Target -eq 'vps') {
            $SshHost = Read-Required "SSH-адрес или алиас VPS (например: mos или root@185.231.246.182)"
        } else {
            $SshHost = Read-Required "SSH-адрес роутера OpenWrt (например: root@192.168.1.1)"
        }
    }

    if ($Target -eq 'vps') {
        $existingEnv = $null
        if (-not $ResetTestVps) {
            Write-Host "Проверяю наличие существующей установки OWRT Hub на $SshHost..." -ForegroundColor DarkGray
            $probe = & ssh.exe -o BatchMode=yes -o ConnectTimeout=6 $SshHost "if [ -r /etc/owrt-remote/hub.env ]; then grep -E '^(OWRT_REMOTE_TLS_MODE|OWRT_REMOTE_DOMAIN|OWRT_REMOTE_CAMO_DOMAIN)=' /etc/owrt-remote/hub.env; fi" 2>$null
            if ($LASTEXITCODE -eq 0 -and $probe) {
                $existingEnv = @{}
                foreach ($line in $probe) {
                    if ($line -match '^([^=]+)=(.*)$') { $existingEnv[$matches[1]] = $matches[2].Trim() }
                }
            }
        }

        $needModeWizard = $true
        if ($existingEnv -and $existingEnv['OWRT_REMOTE_DOMAIN']) {
            Write-Host ""
            Write-Host "На сервере $SshHost уже установлен OWRT Hub:" -ForegroundColor Green
            Write-Host "  Режим:           $($existingEnv['OWRT_REMOTE_TLS_MODE'])"
            Write-Host "  Домен панели:    $($existingEnv['OWRT_REMOTE_DOMAIN'])"
            if ($existingEnv['OWRT_REMOTE_CAMO_DOMAIN']) {
                Write-Host "  Домен-заглушка:  $($existingEnv['OWRT_REMOTE_CAMO_DOMAIN'])"
            }
            Write-Host ""
            Write-Host "Выберите действие:" -ForegroundColor White
            Write-Host "  1. Обновить OWRT Hub с сохранением текущих настроек (рекомендуется)"
            Write-Host "  2. Изменить режим работы или домены"
            $act = Read-Choice "Введите номер (1 или 2)" "1"
            if ($act -eq '1') {
                $TlsMode = if ($existingEnv['OWRT_REMOTE_TLS_MODE']) { $existingEnv['OWRT_REMOTE_TLS_MODE'] } else { 'sni-mux' }
                $Domain = $existingEnv['OWRT_REMOTE_DOMAIN']
                $CamoDomain = if ($existingEnv['OWRT_REMOTE_CAMO_DOMAIN']) { $existingEnv['OWRT_REMOTE_CAMO_DOMAIN'] } else { '' }
                $needModeWizard = $false
            }
        }

        if ($needModeWizard) {
            Write-Host ""
            Write-Host "Выберите режим работы OWRT Hub на сервере:" -ForegroundColor White
            Write-Host "  1. Всё на 443 порту — Stealth (self-steal & self-sni, рекомендуется)"
            Write-Host "     Наружу открыт только TCP 443 (и 80 для сертификата)." -ForegroundColor DarkGray
            Write-Host "     Xray скрыт за Reality и живым сайтом-заглушкой. Нужны 2 домена." -ForegroundColor DarkGray
            Write-Host "  2. Стандартный HTTPS (managed)"
            Write-Host "     Панель на 443, туннель Xray на порту 8445. Подходит для 1 домена или IP." -ForegroundColor DarkGray
            Write-Host "  3. За внешним reverse-proxy (external)"
            Write-Host "     Если перед панелью уже работает Nginx Proxy Manager / Caddy / Traefik." -ForegroundColor DarkGray
            Write-Host "  4. Локальная проверка по HTTP (none)"
            Write-Host "     Только 127.0.0.1:8088 для доступа через SSH-туннель (без внешних портов)." -ForegroundColor DarkGray
            Write-Host ""
            $modePick = Read-Choice "Введите номер режима (1-4)" "1"
            switch ($modePick) {
                '1' { $TlsMode = 'sni-mux' }
                '2' { $TlsMode = 'managed' }
                '3' { $TlsMode = 'external' }
                '4' { $TlsMode = 'none' }
                default { throw "Неверный выбор '$modePick'. Укажите номер от 1 до 4." }
            }

            if ([string]::IsNullOrWhiteSpace($Domain)) {
                $Domain = Read-Required "Домен панели (без https://, например: hub.example.com)"
            }
            if ($TlsMode -eq 'sni-mux' -and [string]::IsNullOrWhiteSpace($CamoDomain)) {
                Write-Host "Для Stealth-режима (self-steal & self-sni) нужен второй домен под сайт-заглушку." -ForegroundColor DarkGray
                $CamoDomain = Read-Required "Домен-заглушка / Reality SNI (например: status.example.com)"
            }
        }
    } elseif ($Target -eq 'router') {
        if (-not $InstallWol) {
            Write-Host ""
            Write-Host "Установить дополнительно пакет Wake-on-LAN (etherwake)?" -ForegroundColor White
            Write-Host "  1. Нет, только базовые компоненты (рекомендуется)"
            Write-Host "  2. Да, установить Wake-on-LAN"
            $wolPick = Read-Choice "Введите номер (1 или 2)" "1"
            if ($wolPick -eq '2') { $InstallWol = $true }
        }
    }

    Write-Host ""
    Write-Host "--- Итог перед запуском ---" -ForegroundColor Cyan
    Write-Host "  Цель:       $Target ($SshHost)"
    if ($Target -eq 'vps') {
        Write-Host "  Операция:   $(if ($ResetTestVps) { 'Полная переустановка с нуля' } else { 'Установка / обновление' })"
        Write-Host "  Режим:      $TlsMode"
        Write-Host "  Панель:     $Domain"
        if ($CamoDomain) { Write-Host "  Заглушка:   $CamoDomain" }
    } else {
        Write-Host "  Операция:   $(if ($ResetRouter) { 'Полная переустановка с нуля (PURGE)' } else { 'Установка / обновление (настройки сохраняются)' })"
    }
    $confirm = Read-Host "Нажмите Enter для продолжения или введите n для отмены"
    if ($confirm -match '^[nNнН]') {
        Write-Host "Отменено пользователем." -ForegroundColor Yellow
        exit 0
    }
}

if ([string]::IsNullOrWhiteSpace($TlsMode)) { $TlsMode = 'sni-mux' }

if ($Target -eq 'vps') {
    Write-Host "=== Установка / обновление OWRT Hub (VPS) на $SshHost ===" -ForegroundColor Cyan

    if ($ResetTestVps) {
        Write-Host "[1/3] Очистка старой установки OWRT Hub на тестовом VPS..." -ForegroundColor Yellow
        $cleanScript = @'
set -u
systemctl stop owrt-remote owrt-remote-xray nginx 2>/dev/null || true
systemctl disable owrt-remote owrt-remote-xray 2>/dev/null || true
rm -rf /opt/owrt-remote /var/lib/owrt-remote /etc/owrt-remote
rm -f /etc/systemd/system/owrt-remote.service
rm -rf /etc/systemd/system/owrt-remote.service.d
rm -f /etc/nginx/sites-enabled/owrt-remote* /etc/nginx/sites-available/owrt-remote* /etc/nginx/conf.d/owrt-remote* /etc/nginx/modules-enabled/99-owrt-remote-stream.conf
rm -rf /var/www/owrt-remote-status /etc/xray/owrt-remote.json
[ -f /etc/nginx/nginx.conf ] && sed -i 's/ if=\$owrt_remote_access_log//g' /etc/nginx/nginx.conf || true
ufw --force delete allow 8445/tcp 2>/dev/null || true
ufw --force delete allow 8443/tcp 2>/dev/null || true
systemctl daemon-reload
'@
        Invoke-RemoteBash $SshHost $cleanScript
    }

    Write-Host "[2/3] Загрузка локального дерева vps/ и camouflage/ на $SshHost..." -ForegroundColor Cyan
    $tmpArchive = Join-Path $env:TEMP "owrt-vps-local-$PID.tar.gz"
    try {
        Push-Location $repoRoot
        & tar.exe -czf $tmpArchive vps camouflage
        if ($LASTEXITCODE -ne 0) { throw 'Не удалось создать архив vps/' }
        Pop-Location
        & scp.exe -O $tmpArchive "${SshHost}:/tmp/owrt-vps-local.tar.gz"
        if ($LASTEXITCODE -ne 0) { throw 'SCP архива на VPS не удался' }
    } finally {
        Remove-Item -LiteralPath $tmpArchive -Force -ErrorAction SilentlyContinue
    }

    Write-Host "[3/3] Запуск локального HTTP-источника и vps/install.sh..." -ForegroundColor Cyan
    $autoHttps = if ($TlsMode -eq 'http') { '0' } else { '1' }
    $domainEnv = if ($Domain) { "export OWRT_REMOTE_DOMAIN='$Domain'" } else { '' }
    $camoEnv = if ($CamoDomain) { "export OWRT_REMOTE_CAMO_DOMAIN='$CamoDomain'`nexport OWRT_REMOTE_REALITY_SNI='$CamoDomain'" } else { '' }
    $passEnv = if ($HubPassword) { "export HUB_PASSWORD='$HubPassword'" } else { '' }
    $installVpsCmd = @'
set -eu
rm -rf /tmp/owrt-repo-src /tmp/owrt-http-port
mkdir -p /tmp/owrt-repo-src
tar -xzf /tmp/owrt-vps-local.tar.gz -C /tmp/owrt-repo-src
rm -f /tmp/owrt-vps-local.tar.gz
find /tmp/owrt-repo-src -type f \( -name '*.sh' -o -name '*.py' \) -exec sed -i 's/\r$//' {} +

python3 - <<'PY' &
import functools, http.server, socketserver
class ReuseTCPServer(socketserver.TCPServer):
    allow_reuse_address = True
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory='/tmp/owrt-repo-src')
with ReuseTCPServer(('127.0.0.1', 0), handler) as httpd:
    with open('/tmp/owrt-http-port', 'w') as pf:
        pf.write(str(httpd.server_address[1]))
    httpd.serve_forever()
PY
SRV_PID=$!
trap 'kill $SRV_PID 2>/dev/null || true; rm -rf /tmp/owrt-repo-src /tmp/owrt-http-port' EXIT
for _i in 1 2 3 4 5 6 7 8 9 10; do [ -s /tmp/owrt-http-port ] && break; sleep 0.2; done
HTTP_PORT=$(cat /tmp/owrt-http-port)

export RAW_URL="http://127.0.0.1:$HTTP_PORT"
export OWRT_REMOTE_PORT='__HUB_PORT__'
export OWRT_REMOTE_TLS_MODE='__TLS_MODE__'
export AUTO_HTTPS='__AUTO_HTTPS__'
export HUB_CONFIRM=1
__DOMAIN_ENV__
__CAMO_ENV__
__PASS_ENV__
if [ -e /opt/owrt-remote/owrt-remote-hub.py ] || [ -e /var/lib/owrt-remote/hub.db ]; then
    sh /tmp/owrt-repo-src/vps/install.sh update
else
    sh /tmp/owrt-repo-src/vps/install.sh install
fi
'@.Replace('__HUB_PORT__', "$HubPort").Replace('__TLS_MODE__', $TlsMode).Replace('__AUTO_HTTPS__', $autoHttps).Replace('__DOMAIN_ENV__', $domainEnv).Replace('__CAMO_ENV__', $camoEnv).Replace('__PASS_ENV__', $passEnv)
    Invoke-RemoteBash $SshHost $installVpsCmd
    Write-Host "[DONE] Установка / обновление VPS завершена." -ForegroundColor Green
}

if ($Target -eq 'router') {
    Write-Host "=== Установка / обновление клиента OWRT Hub на $SshHost ===" -ForegroundColor Cyan

    if ($ResetRouter) {
        Write-Host "[1/3] Очистка старой установки на роутере (PURGE=1)..." -ForegroundColor Yellow
        & scp.exe -O (Join-Path $repoRoot 'uninstall.sh') "${SshHost}:/tmp/owrt-uninstall.sh"
        Invoke-RemoteBash $SshHost "sed -i 's/\r$//' /tmp/owrt-uninstall.sh && PURGE=1 sh /tmp/owrt-uninstall.sh && rm -f /tmp/owrt-uninstall.sh"
    }

    Write-Host "[2/3] Загрузка локальных файлов клиента на $SshHost..." -ForegroundColor Cyan
    $tmpArchive = Join-Path $env:TEMP "owrt-router-local-$PID.tar.gz"
    try {
        Push-Location $repoRoot
        & tar.exe -czf $tmpArchive install.sh uninstall.sh files
        if ($LASTEXITCODE -ne 0) { throw 'Не удалось создать архив клиента' }
        Pop-Location
        & scp.exe -O $tmpArchive "${SshHost}:/tmp/owrt-router-local.tar.gz"
        if ($LASTEXITCODE -ne 0) { throw 'SCP архива на роутер не удался' }
    } finally {
        Remove-Item -LiteralPath $tmpArchive -Force -ErrorAction SilentlyContinue
    }

    Write-Host "[3/3] Запуск install.sh на роутере..." -ForegroundColor Cyan
    $wolFlag = if ($InstallWol) { '1' } else { '0' }
    $installRouterCmd = @'
set -eu
rm -rf /tmp/owrt-router-src
mkdir -p /tmp/owrt-router-src
tar -xzf /tmp/owrt-router-local.tar.gz -C /tmp/owrt-router-src
rm -f /tmp/owrt-router-local.tar.gz
find /tmp/owrt-router-src -type f -exec sed -i 's/\r$//' {} +
OWRT_REMOTE_INSTALL_WOL='__WOL__' sh /tmp/owrt-router-src/install.sh
rm -rf /tmp/owrt-router-src
'@.Replace('__WOL__', $wolFlag)
    Invoke-RemoteBash $SshHost $installRouterCmd
    Write-Host "[DONE] Установка / обновление на роутер завершена." -ForegroundColor Green
}
