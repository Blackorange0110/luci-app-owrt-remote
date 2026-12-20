"""Run the production service functions under BusyBox ash without touching UCI."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
INIT = (ROOT / 'files/etc/init.d/owrt-remote').read_text()
AGENT = (ROOT / 'files/usr/sbin/owrt-remote').read_text()
HELPERS = AGENT[AGENT.index('luci_owns_socket()'):AGENT.index('render_client_config()')]
SHELL = ['busybox', 'ash'] if shutil.which('busybox') else ['bash']


def run(script, data=b''):
    return subprocess.run(SHELL + ['-c', script], input=data, capture_output=True, check=True).stdout.decode()


class LoopbackTests(unittest.TestCase):
    def launch(self, *args):
        shell = INIT + """
procd_open_instance() { echo "$1"; }
procd_set_param() { if [ "$1" = command ]; then printf '%s\\n' "$@"; fi; }
procd_close_instance() { :; }
luci_instance || echo skipped
"""
        return run(shell, ('\0'.join(args) + '\0').encode()).splitlines()

    def test_only_local_http_preserves_handlers_and_auth(self):
        options = ['-h', '/www', '-x', '/cgi-bin', '-u', '/ubus', '-c', '/etc/httpd.conf',
                   '-o', '/cgi-bin/luci', '-O', '/usr/share/ucode/luci/uhttpd.uc', '-D', '-R']
        args = ['/usr/sbin/uhttpd', '-f', '-p', '0.0.0.0:80', '-p', '[::]:80', '-s',
                '0.0.0.0:443', '-C', '/cert', '-K', '/key', '-q'] + options
        expected = ['luci', 'command', '/usr/sbin/uhttpd', '-f', '-p', '127.0.0.1:8080'] + options
        self.assertEqual(self.launch(*args), expected)
        self.assertEqual(self.launch(*args), expected)

    def test_incompatible_main_never_cloned(self):
        for args in (['-p','80'], ['-p','8081','-q'], ['-p','80','-q','-a'],
                     ['-p','80','-q','-s'], ['-p','80','-q','-Z']):
            self.assertEqual(self.launch(*args), ['skipped'])

    def test_socket_owner_and_custom_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'pid').write_text('42')
            (root/'42/fd').mkdir(parents=True)
            (root/'42/exe').symlink_to('/usr/sbin/uhttpd')
            (root/'42/fd/5').symlink_to('socket:[123]')
            (root/'net').mkdir()
            script = HELPERS.replace('/var/run/owrt-remote-luci.pid',tmp+'/pid').replace('/proc/',tmp+'/')
            def port(inode='123', host='127.0.0.1', configured=80, redirect=1, addr='0100007F'):
                (root/'net/tcp').write_text(f'0: {addr}:1F90 0 0A 0 0 0 0 0 {inode}\n')
                return run(script + f"""
uci_get() {{ case "$1" in admin_host) echo {host};; admin_port) echo {configured};; esac; }}
uci() {{ echo {redirect}; }}
truthy() {{ [ "$1" = 1 ]; }}
effective_admin_port
""")
            self.assertEqual(port(), '8080')
            self.assertEqual(port(host='localhost'), '8080')
            self.assertEqual(port(configured=8080, inode='987'), '8080')  # custom, no managed section
            self.assertEqual(port(inode='987'), '80')
            self.assertEqual(port(addr='00000000'), '80')
            self.assertEqual(port(host='192.168.1.1'), '80')
            self.assertEqual(port(configured=8888), '8888')
            self.assertEqual(port(redirect=0), '80')
            (root/'pid').unlink()
            pilot = script + """
uci_get() { case "$1" in admin_host) echo 127.0.0.1;; admin_port) echo 8080;; esac; }
uci() { case "$3" in *.listen_http) echo 127.0.0.1:8080;; *.redirect_https) echo 0;; esac; }
ubus() { echo '{}'; }
jsonfilter() { echo 42; }
effective_admin_port
"""
            self.assertEqual(run(pilot), '8080')
            (root/'42/fd/5').unlink()
            self.assertEqual(run(pilot), '80')
            self.assertEqual(port(), '80')
    def test_port_reservation_and_disabled_redirect(self):
        for redirect, reservation, reason in [
            ('1', "uhttpd.other.listen_http='0.0.0.0:8080'", 'reserved'),
            ('enabled', "uhttpd.other.listen_https='[::]:8080'", 'reserved'),
            ('1', "uhttpd.other.listen_http='127.0.0.1:80800'", 'No compatible'),
            ('0', '', ''),
        ]:
            with self.subTest(reservation=reservation):
                command = INIT.replace('/proc/net/tcp', '/no-such-proc/tcp') + """
uci_get() { echo "$2"; }
pidof() { :; }
logger() { echo "$*"; }
uci() { case "$2" in get) echo %s;; show) echo "%s";; esac; }
start_luci_loopback
""" % (redirect, reservation)
                output = run(command)
                if reason:
                    self.assertIn(reason, output)
                else:
                    self.assertEqual(output, '')

    def test_heartbeat_reports_rendered_target(self):
        for target, expected in [('127.0.0.1:8080', '8080'), ('127.0.0.1:80', '80'),
                                 ('127.0.0.1:80801', '80'), ('', '80')]:
            script = HELPERS + """
uci_get() { echo "$2"; }
jsonfilter() { echo "%s"; }
reported_admin_port
""" % target
            self.assertEqual(run(script), expected)


class HubRouteTests(unittest.TestCase):
    def setUp(self):
        import sqlite3
        from tests.test_release_numbering import load_hub
        self.hub = load_hub()
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.hub.init_db(self.db)
        self.hub.upsert_router(self.db, {
            'id': 'any-router', 'entry_port': 18095, 'ssh_entry_port': 19095,
            'vps_host': 'hub.example', 'admin_host': '127.0.0.1', 'admin_port': 80,
            'vless_uuid': '11111111-1111-4111-8111-111111111111',
            'ssh_vless_uuid': '22222222-2222-4222-8222-222222222222',
        })
        self.identity = self.hub.router_agent_identity(self.row())

    def row(self):
        return self.hub.get_router(self.db, 'any-router')

    def beat(self, **fields):
        return self.hub.heartbeat(self.db, dict(
            id='any-router', agent_identity=self.identity, **fields))['_xray_reload_required']

    def test_changes_reload_once_and_rollback_restores_route(self):
        self.assertTrue(self.beat(admin_port=80))
        self.assertFalse(self.beat(admin_port=80))
        self.assertTrue(self.beat(admin_port=80, effective_admin_port=8080))
        self.assertFalse(self.beat(admin_port=80, effective_admin_port=8080))
        row = self.row()
        self.assertEqual(row['admin_port'], 80)
        self.assertEqual(self.hub.build_openwrt_config_payload(row, 'https://hub.example')['admin_port'], 80)
        from unittest.mock import patch
        with patch.object(self.hub, "server_transport_settings", return_value={"security": "tls"}):
            server = self.hub.make_server_xray_config([row])
        portal = next(x for x in server['inbounds'] if x['tag'] == 'entry-any-router')
        self.assertEqual(portal['settings']['rewritePort'], 8080)
        client = self.hub.make_router_xray_config(row)
        admin = next(x for x in client['outbounds'] if x['tag'] == 'router-admin')
        self.assertEqual(admin['settings']['redirect'], '127.0.0.1:8080')
        self.assertEqual(admin['settings']['finalRules'][0]['port'], 8080)
        self.assertTrue(self.beat(admin_port=80))
        self.assertFalse(self.beat(admin_port=80))
        self.assertTrue(self.beat(admin_port=8080))
        self.assertFalse(self.beat(admin_port=8080))
        self.assertTrue(self.beat(admin_host='192.168.1.2', admin_port=8080))

    def test_effective_override_is_narrow(self):
        for host, port, claimed in [('192.168.1.1', 80, 8080), ('127.0.0.1', 9000, 8080),
                                    ('127.0.0.1', 80, 22), ('localhost', 80, '8080')]:
            self.beat(admin_host=host, admin_port=port, effective_admin_port=claimed)
            self.assertEqual(self.hub.admin_tunnel_target(self.row()), (host, port))
