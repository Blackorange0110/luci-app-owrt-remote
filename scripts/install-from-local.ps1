<#
.SYNOPSIS
    Скрипт установки OWRT Hub с нуля из локального репозитория на тестовый VPS и OpenWrt-роутеры.
.EXAMPLE
    # 1) Полная переустановка тестового VPS (mos) с нуля (с предварительной очисткой):
    .\scripts\install-from-local.ps1 -Target vps -SshHost mos -ResetTestVps -Domain mos-hub.blackorange.uk -TlsMode external

    # 2) Полная установка на роутер с нуля (с предварительным uninstall PURGE=1):
    .\scripts\install-from-local.ps1 -Target router -SshHost root@100.64.0.36 -ResetRouter
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('vps', 'router')]
    [string]$Target,

    [Parameter(Mandatory = $true)]
    [string]$SshHost,

    [switch]$ResetTestVps,
    [switch]$ResetRouter,

    # Параметры VPS
    [string]$Domain = '',
    [string]$CamoDomain = '',
    [ValidateSet('external', 'managed', 'sni-mux', 'port8444', 'http')]
    [string]$TlsMode = 'sni-mux',
    [string]$HubPassword = '',
    [int]$HubPort = 8088,

    # Параметры роутера
    [switch]$InstallWol
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot

function Invoke-RemoteBash([string]$TargetHost, [string]$ScriptText) {
    $lf = ($ScriptText -replace "`r`n", "`n").TrimEnd("`n") + "`n"
    $psi = [System.Diagnostics.ProcessStartInfo]::new('ssh.exe', "$TargetHost `"sh -s`"")
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $proc = [System.Diagnostics.Process]::Start($psi)
    $bytes = [System.Text.UTF8Encoding]::new($false).GetBytes($lf)
    $proc.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
    $proc.StandardInput.Close()
    $proc.WaitForExit()
    if ($proc.ExitCode -ne 0) { throw "Удалённая команда на $TargetHost завершилась с кодом $($proc.ExitCode)" }
}

if ($Target -eq 'vps') {
    Write-Host "=== Установка OWRT Hub (VPS) с нуля на $SshHost ===" -ForegroundColor Cyan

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

    Write-Host "[2/3] Загрузка локального дерева vps/ на $SshHost..." -ForegroundColor Cyan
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
sh /tmp/owrt-repo-src/vps/install.sh install
'@.Replace('__HUB_PORT__', "$HubPort").Replace('__TLS_MODE__', $TlsMode).Replace('__AUTO_HTTPS__', $autoHttps).Replace('__DOMAIN_ENV__', $domainEnv).Replace('__CAMO_ENV__', $camoEnv).Replace('__PASS_ENV__', $passEnv)
    Invoke-RemoteBash $SshHost $installVpsCmd
    Write-Host "[DONE] Установка VPS завершена." -ForegroundColor Green
}

if ($Target -eq 'router') {
    Write-Host "=== Установка клиента OWRT Hub с нуля на $SshHost ===" -ForegroundColor Cyan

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
    $wolVal = if ($InstallWol) { '1' } else { '0' }
    $installRouterCmd = @"
set -eu
rm -rf /tmp/owrt-router-src
mkdir -p /tmp/owrt-router-src
tar -xzf /tmp/owrt-router-local.tar.gz -C /tmp/owrt-router-src
rm -f /tmp/owrt-router-local.tar.gz
find /tmp/owrt-router-src -type f -exec sed -i 's/\r$//' {} +
OWRT_INSTALL_WOL='$wolVal' sh /tmp/owrt-router-src/install.sh
rm -rf /tmp/owrt-router-src
"@
    Invoke-RemoteBash $SshHost $installRouterCmd
    Write-Host "[DONE] Установка на роутер завершена." -ForegroundColor Green
}
