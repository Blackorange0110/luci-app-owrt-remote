"""Регрессии пути установки VPS, найденные приёмкой в VM (VM-ACCEPT §5-7).

Каждый дефект здесь закреплён проверкой, которая воспроизводится без VM:

* F1 — guard действующего HTTPS-vhost обязан видеть vhost за симлинком
  ``sites-enabled/…`` (``grep -r`` по симлинку не идёт);
* дубли nginx — установка не имеет права оставлять второй
  ``listen 80 default_server``, второй stream на 443 и второй блок на 9443;
* F3 — отчёт установщика не должен рапортовать «порт 80 не ответил», когда
  проверка шла до подъёма nginx;
* F5 — без доверенного сертификата reverse TLS юнит Xray не уходит в цикл
  рестартов, а падает один раз с внятным сообщением;
* F7 — если установщик трогает ufw, SSH открывается до включения firewall;
* F4 — чужой ``xray.service`` официального установщика не конкурирует с
  ``owrt-remote-xray``.
"""
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
INSTALL = (ROOT / 'vps/install.sh').read_text(encoding='utf-8')
HTTPS = (ROOT / 'vps/enable-https.sh').read_text(encoding='utf-8')
UNINSTALL = (ROOT / 'vps/uninstall-vps.sh').read_text(encoding='utf-8')


def posix_shell():
    shell = shutil.which('sh')
    if shell:
        return shell
    if os.name == 'nt':
        candidate = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Git/usr/bin/sh.exe'
        if candidate.is_file():
            return str(candidate)
    return None


SH = posix_shell()


def wsl_shell():
    """WSL даёт настоящие симлинки и Linux-grep там, где Windows их не умеет."""
    if os.name != 'nt' or not shutil.which('wsl'):
        return None
    try:
        result = subprocess.run(['wsl', '-e', 'sh', '-c', 'PATH=/usr/bin:/bin; export PATH; echo ok'],
                                capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return ['wsl', '-e', 'sh', '-s'] if result.returncode == 0 and 'ok' in result.stdout else None


WSL = wsl_shell() if SH else None


HEREDOC = re.compile(r"<<-?\s*'?([A-Za-z_][A-Za-z0-9_]*)'?")


def extract(source, *names):
    """Вытащить определения функций из sh-скрипта как есть.

    Закрывающая `}` функции ищется вне heredoc: внутри nginx-конфигов есть
    строки `}` в первой колонке, и простой regex обрезал бы функцию.
    """
    lines = source.splitlines()
    chunks = []
    for name in names:
        start = None
        for index, line in enumerate(lines):
            if line.startswith(name + '() {'):
                start = index
                break
        if start is None:
            raise AssertionError('функция не найдена: ' + name)
        heredoc = None
        index = start + 1
        while index < len(lines):
            line = lines[index]
            if heredoc is not None:
                if line.strip() == heredoc:
                    heredoc = None
                index += 1
                continue
            match = HEREDOC.search(line)
            if match:
                heredoc = match.group(1)
                index += 1
                continue
            if line == '}':
                break
            index += 1
        else:
            raise AssertionError('не закрыта функция: ' + name)
        chunks.append('\n'.join(lines[start:index + 1]) + '\n')
    return '\n'.join(chunks)


def retarget(code):
    """Перенаправить абсолютные пути в тестовый ROOT (без правки продукта)."""
    for prefix in ('/etc/nginx', '/var/www', '/etc/systemd', '/etc/xray',
                   '/etc/letsencrypt', '/run/owrt-remote-xray', '/opt/owrt-remote',
                   '/etc/owrt-remote'):
        code = code.replace(prefix, '"$ROOT' + prefix + '"')
    return code


PRELUDE = r'''
info() { printf '%s\n' "$*"; }
warn() { printf 'WARN: %s\n' "$*" >&2; }
die()  { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
SUDO=""
ROOT=$(mktemp -d) || exit 3
trap 'rm -rf "$ROOT"' EXIT
'''

STUB_PRELUDE = r'''
mkdir -p "$ROOT/bin"
export ROOT
PATH="$ROOT/bin:$PATH"
export PATH
'''

STUB = r'''cat > "$ROOT/bin/{name}" <<'STUB'
#!/bin/sh
{body}
STUB
chmod +x "$ROOT/bin/{name}"
'''


def stub(name, body):
    return STUB.format(name=name, body=body)


def run(script, wsl=False, timeout=180):
    """Скрипт подаётся в stdin байтами: text=True на Windows превращает \\n
    в \\r\\n, а CRLF ломает и heredoc, и `export`."""
    if wsl:
        argv = WSL
        env = dict(os.environ)
    else:
        argv = [SH, '-s']
        env = dict(os.environ)
        env['PATH'] = str(Path(SH).parent) + os.pathsep + env.get('PATH', '')
    result = subprocess.run(argv, input=script.encode('utf-8'),
                            capture_output=True, env=env, timeout=timeout)
    return subprocess.CompletedProcess(
        result.args, result.returncode,
        result.stdout.decode('utf-8', 'replace'), result.stderr.decode('utf-8', 'replace'))


def value(output, key):
    match = re.search(r'(?m)^' + re.escape(key) + r'=(\S*)', output)
    return match.group(1).strip() if match else None


def line_value(output, key):
    """Значение с пробелами (лог вызовов, человекочитаемый статус)."""
    match = re.search(r'(?m)^' + re.escape(key) + r'=(.*)$', output)
    return match.group(1).strip() if match else None


class NginxLayoutTests(unittest.TestCase):
    """Дубли nginx: один владелец на каждый порт (VM-ACCEPT §6)."""

    def cleanup_script(self, reality_host):
        functions = retarget(extract(HTTPS, 'remove_stale_nginx_file', 'cleanup_stale_nginx_configs'))
        return (PRELUDE + '\nHTTP_PORT=80\nHTTPS_PORT=443\nPANEL_TLS_PORT=8444\n'
                'XRAY_LISTEN_PORT=8443\nCAMO_PORT=9443\nREALITY_HOST="%s"\n' % reality_host +
                '\nmkdir -p "$ROOT/etc/nginx/conf.d" "$ROOT/etc/nginx/sites-available" '
                '"$ROOT/etc/nginx/sites-enabled" "$ROOT/etc/nginx/modules-enabled" '
                '"$ROOT/etc/nginx/stream.d"\n' +
                # канонические файлы текущего установщика
                'printf "server {\\n\\tlisten 80 default_server;\\n}\\n" '
                '> "$ROOT/etc/nginx/sites-available/owrt-remote"\n'
                'ln -sf "$ROOT/etc/nginx/sites-available/owrt-remote" '
                '"$ROOT/etc/nginx/sites-enabled/owrt-remote"\n'
                'printf "server {\\n\\tlisten 127.0.0.1:9443 ssl;\\n}\\n" '
                '> "$ROOT/etc/nginx/conf.d/owrt-remote-status.conf"\n'
                'printf "stream {\\n\\tserver {\\n\\t\\tlisten 443;\\n\\t}\\n}\\n" '
                '> "$ROOT/etc/nginx/modules-enabled/99-owrt-remote-stream.conf"\n' +
                # дубли раннего установщика 201-1
                'printf "server {\\n\\tlisten 80 default_server;\\n}\\n" '
                '> "$ROOT/etc/nginx/conf.d/owrt-remote.conf"\n'
                'printf "stream {\\n\\tserver {\\n\\t\\tlisten 443;\\n\\t}\\n}\\n" '
                '> "$ROOT/etc/nginx/stream.d/owrt-remote.conf"\n'
                'printf "server {\\n\\tlisten 127.0.0.1:9443 ssl;\\n}\\n" '
                '> "$ROOT/etc/nginx/conf.d/status-camouflage.conf"\n' +
                functions + '\n' +
                r'''
has() { if [ -e "$1" ] || [ -L "$1" ]; then printf 'yes'; else printf 'no'; fi; }
cleanup_stale_nginx_configs
printf 'conf_d_legacy=%s\n' "$(has "$ROOT/etc/nginx/conf.d/owrt-remote.conf")"
printf 'stream_d_legacy=%s\n' "$(has "$ROOT/etc/nginx/stream.d/owrt-remote.conf")"
printf 'camouflage_legacy=%s\n' "$(has "$ROOT/etc/nginx/conf.d/status-camouflage.conf")"
printf 'canonical_vhost=%s\n' "$(has "$ROOT/etc/nginx/sites-enabled/owrt-remote")"
printf 'canonical_stream=%s\n' "$(has "$ROOT/etc/nginx/modules-enabled/99-owrt-remote-stream.conf")"
printf 'canonical_status=%s\n' "$(has "$ROOT/etc/nginx/conf.d/owrt-remote-status.conf")"
printf 'default_servers=%s\n' "$(cat "$ROOT"/etc/nginx/conf.d/*.conf "$ROOT"/etc/nginx/sites-enabled/* 2>/dev/null | grep -c 'default_server')"
printf 'stream_blocks=%s\n' "$(cat "$ROOT"/etc/nginx/conf.d/*.conf "$ROOT"/etc/nginx/modules-enabled/*.conf "$ROOT"/etc/nginx/stream.d/*.conf "$ROOT"/etc/nginx/sites-enabled/* 2>/dev/null | grep -c '^stream {')"
printf 'listen_9443=%s\n' "$(cat "$ROOT"/etc/nginx/conf.d/*.conf 2>/dev/null | grep -c 'listen 127.0.0.1:9443')"
''')

    def test_sni_mux_keeps_one_stream_and_one_camouflage_block(self):
        result = run(self.cleanup_script('status.example'))
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout
        self.assertEqual(value(output, 'conf_d_legacy'), 'no')
        self.assertEqual(value(output, 'stream_d_legacy'), 'no')
        self.assertEqual(value(output, 'camouflage_legacy'), 'no')
        self.assertEqual(value(output, 'canonical_vhost'), 'yes')
        self.assertEqual(value(output, 'canonical_stream'), 'yes')
        self.assertEqual(value(output, 'canonical_status'), 'yes')
        self.assertEqual(value(output, 'default_servers'), '1', output)
        self.assertEqual(value(output, 'stream_blocks'), '1', output)
        self.assertEqual(value(output, 'listen_9443'), '1', output)
        self.assertIn('Удалён устаревший конфиг nginx', output)

    def test_managed_mode_drops_stale_sni_mux_files(self):
        result = run(self.cleanup_script(''))
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout
        self.assertEqual(value(output, 'canonical_stream'), 'no', output)
        self.assertEqual(value(output, 'canonical_status'), 'no', output)
        self.assertEqual(value(output, 'stream_blocks'), '0', output)
        self.assertEqual(value(output, 'listen_9443'), '0', output)
        # 443/tcp снова принадлежит TLS-панели, а не stream-блоку
        self.assertEqual(value(output, 'canonical_vhost'), 'yes')

    @unittest.skipUnless(WSL or os.name != 'nt', 'нужны настоящие симлинки (WSL/NTFS-привилегия)')
    def test_guard_sees_https_vhost_behind_sites_enabled_symlink(self):
        """F1: `grep -r` симлинк не открывает, `-R` — открывает."""
        functions = retarget(extract(HTTPS, 'has_working_https_vhost'))
        script = (('PATH=/usr/bin:/bin:/usr/sbin:/sbin; export PATH\n' if WSL else PRELUDE) +
                  'ROOT=$(mktemp -d) || exit 3\ntrap \'rm -rf "$ROOT"\' EXIT\n' +
                  'SUDO=""\n' + functions + '\n' +
                  r'''
mkdir -p "$ROOT/etc/nginx/sites-available" "$ROOT/etc/nginx/sites-enabled" "$ROOT/etc/nginx/conf.d"
printf 'server {\n\tlisten 443 ssl;\n\tserver_name hub.example;\n}\n' > "$ROOT/etc/nginx/sites-available/owrt-remote"
ln -s "$ROOT/etc/nginx/sites-available/owrt-remote" "$ROOT/etc/nginx/sites-enabled/owrt-remote"
if has_working_https_vhost; then printf 'guard=found\n'; else printf 'guard=missed\n'; fi
rm -f "$ROOT/etc/nginx/sites-enabled/owrt-remote" "$ROOT/etc/nginx/sites-available/owrt-remote"
printf '# listen 443 ssl;\nserver { listen 80; }\n' > "$ROOT/etc/nginx/conf.d/owrt-remote.conf"
if has_working_https_vhost; then printf 'control=found\n'; else printf 'control=missed\n'; fi
''')
        result = run(script, wsl=bool(WSL))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(value(result.stdout, 'guard'), 'found', result.stdout)
        self.assertEqual(value(result.stdout, 'control'), 'missed', result.stdout)

    def test_written_vhosts_use_the_configured_ports(self):
        functions = retarget(extract(HTTPS, 'write_nginx_http_bootstrap_config'))
        script = (PRELUDE + '\nHTTP_PORT=8080\nACME_WEBROOT="$ROOT/state/acme-webroot"\n' +
                  functions + '\nmkdir -p "$ROOT/etc/nginx"\n' +
                  'write_nginx_http_bootstrap_config hub.example\n' +
                  r'''
cat "$ROOT/etc/nginx/sites-available/owrt-remote"
if [ -e "$ROOT/etc/nginx/sites-enabled/owrt-remote" ]; then printf 'enabled=yes\n'; else printf 'enabled=no\n'; fi
''')
        result = run(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('listen 8080 default_server;', result.stdout)
        self.assertIn('server_name hub.example _;', result.stdout)
        self.assertIn('enabled=yes', result.stdout)

    def test_source_uses_recursive_grep_and_cleans_before_guarding(self):
        self.assertIn('grep -REl', HTTPS)
        self.assertNotIn('grep -rEl', HTTPS)
        main = HTTPS.split('main() {', 1)[1]
        self.assertIn('Действующий HTTPS-vhost найден', main)
        self.assertLess(main.index('cleanup_stale_nginx_configs'),
                        main.index('if has_working_https_vhost; then'))
        self.assertLess(main.index('install_nginx'), main.index('cleanup_stale_nginx_configs'))
        # проверка рантайма, а не только nginx -t
        self.assertIn('verify_nginx_runtime', main)
        self.assertLess(main.index('verify_nginx_runtime'), main.index('HTTPS_FINAL_OK=1'))


class WebEntryReportTests(unittest.TestCase):
    """F3: отчёт о публичном входе строится на измеренных кодах ответа."""

    def web_entry_script(self, http_code, https_code):
        functions = extract(INSTALL, 'check_web_entry')
        return (PRELUDE + STUB_PRELUDE +
                stub('curl', '\ncase "$*" in\n  *http://*) printf %s "' + http_code + '" ;;\n'
                              '  *https://*) printf %s "' + https_code + '" ;;\n  *) printf %s "000" ;;\nesac') +
                '\nOWRT_REMOTE_TLS_MODE=managed\nHTTPS_OK=1\nOWRT_REMOTE_DOMAIN=hub.example\n'
                'OWRT_REMOTE_HTTP_PORT=80\nOWRT_REMOTE_HTTPS_PORT=443\nOWRT_REMOTE_PORT=8088\n' +
                functions + '\ncheck_web_entry\n' +
                'printf "state=%s http=%s https=%s\\n" "$WEB_ENTRY_STATE" "$WEB_ENTRY_HTTP" "$WEB_ENTRY_HTTPS"\n')

    def test_working_entry_is_reported_as_ok(self):
        result = run(self.web_entry_script('301', '200'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(value(result.stdout, 'state'), 'ok', result.stdout)

    def test_broken_entry_is_reported_as_failed(self):
        result = run(self.web_entry_script('000', '000'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(value(result.stdout, 'state'), 'failed', result.stdout)

    def test_missing_https_is_not_reported_as_port_80_failure(self):
        functions = extract(INSTALL, 'check_web_entry')
        result = run(PRELUDE + 'OWRT_REMOTE_TLS_MODE=managed\nHTTPS_OK=0\nOWRT_REMOTE_DOMAIN=hub.example\n' +
                     'OWRT_REMOTE_HTTP_PORT=80\nOWRT_REMOTE_HTTPS_PORT=443\n' + functions +
                     '\ncheck_web_entry\nprintf "state=%s\\n" "$WEB_ENTRY_STATE"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(value(result.stdout, 'state'), 'https-not-configured')

    def test_report_prints_only_measured_facts(self):
        functions = extract(INSTALL, 'print_result')
        common = (PRELUDE + 'APP_NAME="OWRT Hub"\nINSTALLER_VERSION="201-2"\nTLS_MODE=managed\n'
                  'OWRT_REMOTE_TLS_MODE=managed\nOWRT_REMOTE_DOMAIN=hub.example\nOWRT_REMOTE_CAMO_DOMAIN=\n'
                  'OWRT_REMOTE_PORT=8088\nOWRT_REMOTE_BIND=127.0.0.1\nOWRT_REMOTE_HTTP_PORT=80\n'
                  'OWRT_REMOTE_HTTPS_PORT=443\nOWRT_REMOTE_VLESS_PUBLIC_PORT=8445\nHUB_ENV=/etc/owrt-remote/hub.env\n'
                  'HUB_LOGIN=admin\nHUB_PASSWORD=secret\nHTTPS_OK=1\n' + functions)
        ok = run(common + '\nWEB_ENTRY_STATE=ok\nWEB_ENTRY_HTTP=301\nWEB_ENTRY_HTTPS=200\n'
                 'XRAY_STATE=active\nUFW_STATE=active\nprint_result\n')
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn('http :80 -> 301', ok.stdout)
        self.assertNotIn('не ответил', ok.stdout)
        self.assertIn('Xray reverse: active', ok.stdout)
        self.assertIn('UFW: active', ok.stdout)
        # Ложная тревога установщика формулировалась именно так.
        failed = run(common + '\nWEB_ENTRY_STATE=failed\nWEB_ENTRY_HTTP=000\nWEB_ENTRY_HTTPS=000\nprint_result\n')
        self.assertIn('не отвечает как ожидалось', failed.stdout + failed.stderr)
        skipped = run(common + '\nWEB_ENTRY_STATE=https-not-configured\nHTTPS_OK=0\nprint_result\n')
        self.assertIn('HTTPS не включён', skipped.stdout)

    def test_order_probe_runs_after_nginx_is_up(self):
        install_body = INSTALL.split('do_install() {', 1)[1]
        self.assertLess(install_body.index('enable_https'),
                        install_body.index('check_web_entry'))
        self.assertLess(install_body.index('check_web_entry'),
                        install_body.index('open_firewall'))
        # проба порта 80 из check_hub убрана: она шла до установки nginx
        check_hub = INSTALL.split('check_hub() {', 1)[1].split('\n}\n', 1)[0]
        self.assertNotIn('127.0.0.1/health', check_hub)
        self.assertNotIn('HUB_PORT80_OK', INSTALL)


class XrayWithoutCertificateTests(unittest.TestCase):
    """F5: чистое падение без цикла рестартов."""

    def prepare_script(self):
        match = re.search(r"prepare-xray-runtime\.py >/dev/null <<'PY'\n(.*?)\nPY\n", INSTALL, re.S)
        self.assertIsNotNone(match, 'prepare-xray-runtime.py не найден в install.sh')
        return match.group(1)

    def run_prepare(self, config, runtime):
        with tempfile.TemporaryDirectory() as temporary:
            script = Path(temporary) / 'prepare.py'
            script.write_text(self.prepare_script(), encoding='utf-8')
            env = dict(os.environ)
            env['OWRT_REMOTE_XRAY_CONFIG'] = str(config)
            env['OWRT_REMOTE_XRAY_RUNTIME'] = str(runtime)
            return subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                                  env=env, timeout=60)

    def test_missing_config_fails_once_with_a_readable_message(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary) / 'run/owrt-remote.json'
            result = self.run_prepare(Path(temporary) / 'absent.json', runtime)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn('OWRT-XRAY-CONFIG', result.stderr)
            self.assertIn('render-xray', result.stderr)
            self.assertNotIn('Traceback', result.stderr)
            self.assertFalse(runtime.exists())

    def test_missing_certificate_names_the_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            certificate = Path(temporary) / 'tls/fullchain.pem'
            config = Path(temporary) / 'owrt-remote.json'
            config.write_text(
                '{"inbounds": [{"protocol": "vless", "streamSettings": {"tlsSettings": '
                '{"certificates": [{"certificateFile": "%s", "keyFile": "%s"}]}}}]}'
                % (certificate.as_posix(), certificate.as_posix()), encoding='utf-8')
            result = self.run_prepare(config, Path(temporary) / 'run/owrt-remote.json')
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn('fullchain.pem', result.stderr)
            self.assertIn('OWRT_REMOTE_REVERSE_TLS_CERT', result.stderr)
            self.assertNotIn('Traceback', result.stderr)

    def test_invalid_json_is_a_clean_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / 'owrt-remote.json'
            config.write_text('{not json', encoding='utf-8')
            result = self.run_prepare(config, Path(temporary) / 'run/owrt-remote.json')
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn('OWRT-XRAY-CONFIG', result.stderr)
            self.assertNotIn('Traceback', result.stderr)

    def test_unit_is_skipped_without_config_and_does_not_loop(self):
        unit = INSTALL.split('${OWRT_REMOTE_XRAY_SERVICE}.service" >/dev/null <<EOF', 1)[1].split('\nEOF', 1)[0]
        self.assertIn('ConditionPathExists=$OWRT_REMOTE_XRAY_CONFIG', unit)
        self.assertIn('StartLimitBurst=3', unit)
        self.assertIn('StartLimitIntervalSec=60', unit)
        self.assertIn('RestartPreventExitStatus=2', unit)
        # принятое приёмкой поведение не изменилось
        self.assertIn('User=xray', unit)
        self.assertIn('Group=xray', unit)
        self.assertIn('CapabilityBoundingSet=', unit)
        self.assertIn('AmbientCapabilities=', unit)
        self.assertIn('ProtectSystem=strict', unit)
        self.assertIn('RuntimeDirectoryMode=0700', unit)

    def test_installer_renders_xray_only_with_trusted_certificate(self):
        start_xray = INSTALL.split('start_xray() {', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('reverse_tls_ready', start_xray)
        self.assertIn('render-xray', INSTALL)
        self.assertIn('render-xray', start_xray)
        self.assertIn('run -test', start_xray)
        ready = INSTALL.split('reverse_tls_ready() {', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('reverse-tls.conf', ready)
        self.assertIn('OWRT_REMOTE_REVERSE_TLS_CERT', ready)
        install_body = INSTALL.split('do_install() {', 1)[1]
        self.assertLess(install_body.index('start_xray'),
                        install_body.index('open_firewall'))

    def test_certificate_renewal_starts_the_skipped_unit(self):
        hook = HTTPS.split("renewal-hooks/deploy/owrt-remote-restart.sh >/dev/null <<'EOF'", 1)[1].split('\nEOF', 1)[0]
        self.assertIn('systemctl start owrt-remote-xray', hook)
        self.assertIn('/etc/xray/owrt-remote.json', hook)


class FirewallTests(unittest.TestCase):
    """F7: SSH открывается до включения ufw."""

    def firewall_script(self, mode='auto', sshd_output='port 2222'):
        functions = extract(INSTALL, 'ssh_listen_ports', 'open_firewall')
        return (PRELUDE + STUB_PRELUDE +
                stub('ufw', '\nprintf "%s\\n" "$*" >> "$ROOT/ufw.log"\n'
                            'case "$1" in\n'
                            '  status) if [ -e "$ROOT/ufw.enabled" ]; then printf "Status: active\\n"; '
                            'else printf "Status: inactive\\n"; fi ;;\n'
                            '  --force) : > "$ROOT/ufw.enabled" ;;\n'
                            '  *) : ;;\nesac\nexit 0') +
                (stub('sshd', '\nprintf "%s\\n" "' + sshd_output + '"\nexit 0') if sshd_output else '') +
                '\nOWRT_REMOTE_UFW=' + mode + '\nOWRT_REMOTE_TLS_MODE=managed\n'
                'OWRT_REMOTE_HTTP_PORT=80\nOWRT_REMOTE_HTTPS_PORT=443\n'
                'OWRT_REMOTE_VLESS_PUBLIC_PORT=8445\nOWRT_REMOTE_PORT=8088\n'
                'HUB_DIR="$ROOT/absent"\n' + functions +
                '\nopen_firewall\nprintf "ufw_state=%s\\n" "${UFW_STATE:-}"\n'
                'printf "calls=%s\\n" "$(cat "$ROOT/ufw.log" 2>/dev/null | tr "\\n" "|")"\n')

    def test_ssh_is_opened_before_firewall_is_enabled(self):
        result = run(self.firewall_script())
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = line_value(result.stdout, 'calls')
        self.assertTrue(calls, result.stdout)
        self.assertIn('allow 2222/tcp', calls)
        self.assertIn('--force enable', calls)
        self.assertLess(calls.index('allow 2222/tcp'), calls.index('--force enable'),
                        'SSH обязан быть открыт до ufw --force enable')
        self.assertEqual(line_value(result.stdout, 'ufw_state'), 'active', result.stdout)

    def test_active_firewall_is_not_reenabled(self):
        # включённый firewall: маркер уже есть, повторный enable не нужен
        script = self.firewall_script().replace(
            '\nopen_firewall\n', '\n: > "$ROOT/ufw.enabled"\nopen_firewall\n')
        result = run(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = line_value(result.stdout, 'calls')
        self.assertIn('allow 2222/tcp', calls)
        self.assertNotIn('--force enable', calls)

    def test_opted_out_installer_does_not_touch_ufw_at_all(self):
        result = run(self.firewall_script(mode='off'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(line_value(result.stdout, 'calls'), '', result.stdout)
        self.assertIn('OWRT_REMOTE_UFW=off', result.stdout + result.stderr)
        self.assertIn('ufw allow 22/tcp', result.stderr)

    def test_keep_mode_leaves_a_disabled_firewall_disabled(self):
        result = run(self.firewall_script(mode='keep'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('--force enable', line_value(result.stdout, 'calls') or '')
        self.assertIn('OWRT_REMOTE_UFW=keep', line_value(result.stdout, 'ufw_state') or '')

    def test_ufw_allow_rules_never_hide_the_ssh_port(self):
        # Пустой ответ sshd → консервативный дефолт 22, а не «ничего».
        result = run(self.firewall_script(sshd_output=''))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('allow 22/tcp', line_value(result.stdout, 'calls') or '')

    def test_reverse_firewall_keeps_opening_only_the_actual_port(self):
        # Принятое приёмкой поведение: установщик зовёт штатный
        # `reverse-firewall --apply`, который открывает только порт из
        # /etc/xray/owrt-remote.json (8445 по умолчанию), а не 8088.
        firewall = INSTALL.split('open_firewall() {', 1)[1].split('\n}\n', 1)[0]
        self.assertIn('reverse-firewall --apply', firewall)
        self.assertNotIn('ufw allow "${OWRT_REMOTE_PORT}/tcp"', firewall.split('managed|sni-mux', 1)[0])


class ForeignXrayUnitTests(unittest.TestCase):
    """F4: чужой xray.service не конкурирует с owrt-remote-xray."""

    def take_over_script(self, mode, cat_rc=0):
        functions = extract(INSTALL, 'take_over_foreign_xray_unit')
        return (PRELUDE + STUB_PRELUDE +
                stub('systemctl', '\nprintf "%s\\n" "$*" >> "$ROOT/systemctl.log"\n'
                                  'if [ "$1" = cat ]; then exit ' + str(cat_rc) + '; fi\nexit 0') +
                '\nOWRT_REMOTE_XRAY_MODE=' + mode + '\nOWRT_REMOTE_XRAY_SERVICE=owrt-remote-xray\n' +
                functions + '\ntake_over_foreign_xray_unit\n' +
                'printf "calls=%s\\n" "$(cat "$ROOT/systemctl.log" 2>/dev/null | tr "\\n" "|")"\n')

    def test_managed_mode_disables_and_masks_the_official_unit(self):
        result = run(self.take_over_script('managed'))
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = line_value(result.stdout, 'calls')
        self.assertIn('disable --now xray', calls)
        self.assertIn('mask xray', calls)
        self.assertLess(calls.index('disable --now xray'), calls.index('mask xray'))
        self.assertIn('замаскирован', result.stdout)

    def test_reuse_mode_leaves_the_foreign_unit_alone(self):
        result = run(self.take_over_script('reuse'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(value(result.stdout, 'calls'), '')

    def test_absent_unit_is_not_touched(self):
        result = run(self.take_over_script('managed', cat_rc=1))
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = line_value(result.stdout, 'calls') or ''
        self.assertNotIn('mask', calls)
        self.assertNotIn('disable', calls)

    def test_installer_calls_take_over_only_for_managed_mode(self):
        block = INSTALL.split('install_xray() {', 1)[1].split('\n}\n', 1)[0]
        managed = block.split('managed)', 1)[1]
        self.assertIn('take_over_foreign_xray_unit', managed)
        reuse = block.split('reuse)', 1)[1].split('managed)', 1)[0]
        self.assertNotIn('take_over_foreign_xray_unit', reuse)
        self.assertIn('чужой xray.service', reuse)


class UninstallTests(unittest.TestCase):
    def test_uninstall_removes_every_nginx_config_the_installer_writes(self):
        for name in ('/etc/nginx/conf.d/owrt-remote-map.conf',
                     '/etc/nginx/conf.d/owrt-remote-status.conf',
                     '/etc/nginx/modules-enabled/99-owrt-remote-stream.conf',
                     '/etc/nginx/conf.d/owrt-remote.conf',
                     '/etc/nginx/stream.d/owrt-remote.conf',
                     '/etc/nginx/conf.d/status-camouflage.conf',
                     '/etc/nginx/sites-enabled/owrt-remote',
                     '/etc/nginx/sites-available/owrt-remote'):
            self.assertIn(name, UNINSTALL, name)


@unittest.skipUnless(SH, 'POSIX shell required')
class ShellSyntaxTests(unittest.TestCase):
    def test_touched_scripts_parse(self):
        for relative in ('vps/install.sh', 'vps/enable-https.sh', 'vps/uninstall-vps.sh'):
            with self.subTest(relative=relative):
                result = subprocess.run([SH, '-n', str(ROOT / relative)],
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
