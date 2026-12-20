"""Regression tests for Stage 1 P0/P1 security and stability fixes."""
import importlib.util
import io
import os
from pathlib import Path
import socket
import struct
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
STATE = tempfile.TemporaryDirectory(prefix='owrt-sec-p0-p1-')
spec = importlib.util.spec_from_file_location('security_p0_p1_hub', ROOT / 'vps/owrt-remote-hub.py')
hub = importlib.util.module_from_spec(spec)
import sys
sys.modules[spec.name] = hub
with mock.patch.dict(os.environ, {'OWRT_REMOTE_STATE_DIR': STATE.name}):
    spec.loader.exec_module(hub)


class _DummyHandler(hub.Handler):
    def __init__(self, headers=None, body=b'', client_ip='203.0.113.10'):
        self.headers = headers or {}
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.client_address = (client_ip, 12345)
        self.request = None
        self.path = '/'
        self.responses = []

    def send_json(self, code, data, extra_headers=None):
        self.responses.append((code, data))


class SecurityP0P1Tests(unittest.TestCase):
    def test_captcha_is_one_time_use(self):
        code, token = hub.captcha_challenge()
        self.assertTrue(hub.verify_captcha(token, code))
        self.assertFalse(hub.verify_captcha(token, code))

    def test_totp_replay_protection_blocks_reuse(self):
        secret = 'JBSWY3DPEHPK3PXP'
        ts = 1700000010
        counter = ts // hub.TOTP_PERIOD_SECONDS
        code = hub.totp_token(secret, counter)
        self.assertTrue(hub.verify_totp(secret, code, ts=ts, replay_key='test-owner'))
        self.assertFalse(hub.verify_totp(secret, code, ts=ts, replay_key='test-owner'))

    def test_read_body_enforces_max_bytes_for_content_length_and_chunked(self):
        h1 = _DummyHandler(headers={'Content-Length': '100'}, body=b'a' * 100)
        with self.assertRaisesRegex(ValueError, 'too large'):
            h1.read_body(max_bytes=50)

        chunked = b'a\r\n' + b'x' * 10 + b'\r\n0\r\n\r\n'
        h2 = _DummyHandler(headers={'Transfer-Encoding': 'chunked'}, body=chunked)
        with self.assertRaisesRegex(ValueError, 'too large'):
            h2.read_body(max_bytes=5)

    def test_ws_read_frame_rejects_oversized_frame(self):
        left, right = socket.socketpair()
        try:
            frame = struct.pack('!BBQ', 0x81, 127, 2 * 1024 * 1024)
            right.sendall(frame)
            with self.assertRaisesRegex(ValueError, 'too large'):
                hub.ws_read_frame(left, max_bytes=1024 * 1024)
        finally:
            left.close()
            right.close()

    def test_x_forwarded_headers_ignored_from_untrusted_peer(self):
        h_ext = _DummyHandler(
            headers={'X-Forwarded-For': '10.0.0.1', 'X-Forwarded-Proto': 'https', 'Host': 'example.com'},
            client_ip='198.51.100.7',
        )
        self.assertEqual(h_ext.client_ip(), '198.51.100.7')
        self.assertEqual(h_ext.request_scheme(), 'http')

        h_local = _DummyHandler(
            headers={'X-Forwarded-For': '10.0.0.1', 'X-Forwarded-Proto': 'https', 'Host': 'example.com'},
            client_ip='127.0.0.1',
        )
        self.assertEqual(h_local.client_ip(), '10.0.0.1')
        self.assertEqual(h_local.request_scheme(), 'https')

    def test_wol_rejects_invalid_iface(self):
        h = _DummyHandler()
        with self.assertRaisesRegex(ValueError, 'interface'):
            h.send_router_wol_packet({'id': 'r1', 'ssh_entry_port': 19001}, 'aa:bb:cc:dd:ee:ff', iface='br-lan;id')

    def test_ssh_session_write_short_checks_authorization(self):
        sid = 'sec-test-sid'
        with hub.SSH_HTTP_LOCK:
            hub.SSH_HTTP_SESSIONS[sid] = {'router_id': '__vps__', 'alive': True}
        try:
            body = b'{"sid":"sec-test-sid","data":"id\\n"}'
            h = _DummyHandler(body=body, headers={'Content-Type': 'application/json', 'Content-Length': str(len(body))})
            h.owner_ok = lambda: False
            h.ssh_http_write_short()
            self.assertEqual(h.responses[-1][0], 403)
        finally:
            with hub.SSH_HTTP_LOCK:
                hub.SSH_HTTP_SESSIONS.pop(sid, None)

    def test_sqlite_enables_wal_and_busy_timeout(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / 'test.db'
            with hub.connect(db) as conn:
                hub.init_db(conn)
                mode = conn.execute('pragma journal_mode').fetchone()[0]
                timeout = conn.execute('pragma busy_timeout').fetchone()[0]
            self.assertEqual(str(mode).lower(), 'wal')
            self.assertGreaterEqual(int(timeout), 5000)

    def test_client_scripts_security_and_utf8(self):
        cgi_text = (ROOT / 'files/www/cgi-bin/owrt-remote').read_text(encoding='utf-8')
        self.assertNotIn('HTTP_X_OWRT_PANEL_UPDATE', cgi_text)
        self.assertNotIn("printf '%b'", cgi_text)
        self.assertIn('set -f', cgi_text)

        install_text = (ROOT / 'install.sh').read_text(encoding='utf-8')
        self.assertNotIn('install_file "$rel" 0644', install_text)
        self.assertNotIn('date +%s)-$$', install_text)

        # Should decode cleanly as strict UTF-8
        (ROOT / 'files/usr/lib/owrt-remote/apply-config.sh').read_text(encoding='utf-8')


if __name__ == '__main__':
    unittest.main()
