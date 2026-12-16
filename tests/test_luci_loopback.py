"""Run the production service functions under BusyBox ash without touching UCI."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
INIT = (ROOT / 'files/etc/init.d/owrt-remote').read_text()
AGENT = (ROOT / 'files/usr/sbin/owrt-remote').read_text()
HELPERS = AGENT[AGENT.index('luci_listener_ready()'):AGENT.index('render_client_config()')]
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
            self.assertEqual(port(inode='987'), '80')
            self.assertEqual(port(addr='00000000'), '80')
            self.assertEqual(port(host='192.168.1.1'), '80')
            self.assertEqual(port(configured=8888), '8888')
            self.assertEqual(port(redirect=0), '80')
            (root/'pid').unlink()
            self.assertEqual(port(), '80')
