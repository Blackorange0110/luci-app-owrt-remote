"""Heartbeat firmware_command dispatch + worker: the agent-side command layer.

Sources the real firmware-control.sh into a harness that stubs the owrt-remote
context (json_string/safe_num/uptime_seconds/log/ubus), and exercises
firmware_control_dispatch (validation, claim, idempotency) and
firmware_control_worker (runs firmware-update.sh, saves result.json).
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GIT_BIN = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Git/usr/bin'
SH = str(GIT_BIN / 'sh.exe') if os.name == 'nt' else shutil.which('sh')
TARGET = '25.12.6'
OP = 'a' * 32


@unittest.skipUnless(SH, 'POSIX shell required')
class FirmwareControlTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='owrt-fwctrl-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'router'
        self.bin = self.base / 'bin'
        self.fixture = self.base / 'fixture'
        self.bin.mkdir()
        self.fixture.mkdir()
        for name in ('usr/lib/owrt-remote/firmware-update.sh',
                     'usr/lib/owrt-remote/firmware-control.sh'):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / 'files' / name).read_bytes())
            target.chmod(0o755)
        self.bootfile = self.base / 'boot_id'
        self.bootfile.write_text('boot-a\n', newline='\n')
        self.image = b'firmware-image-bytes'
        self.image_sha = hashlib.sha256(self.image).hexdigest()
        (self.fixture / 'image.bin').write_bytes(self.image)
        (self.fixture / 'packages.txt').write_text('xray-core\n', newline='\n')
        (self.fixture / 'config.uci').write_text('config interface lan\n', newline='\n')
        (self.fixture / 'owut-check.json').write_text(
            json.dumps({'available': 1, 'target': TARGET}), newline='\n')
        (self.fixture / 'owut-download.json').write_text(
            json.dumps({'downloaded': 1, 'sha256': self.image_sha, 'size': len(self.image)}), newline='\n')
        self.ubuslog = self.base / 'ubuslog'
        self.make_shims()
        self.env = dict(
            os.environ,
            OWRT_FIRMWARE_ROOT=self.root.as_posix(),
            OWRT_REMOTE_FIRMWARE_STATE=(self.root / 'etc/owrt-remote/firmware').as_posix(),
            OWRT_REMOTE_FIRMWARE_RUNTIME=(self.root / 'tmp/owrt-remote-firmware').as_posix(),
            OWRT_REMOTE_FIRMWARE_SCRIPT=(self.root / 'usr/lib/owrt-remote/firmware-update.sh').as_posix(),
            FW_BOOT_ID_FILE=self.bootfile.as_posix(),
            FW_OP_ID=OP,
            FIXTURE=self.fixture.as_posix(),
            UBUSLOG=self.ubuslog.as_posix(),
        )
        self.env['PATH'] = str(self.bin) + os.pathsep + (str(GIT_BIN) + os.pathsep if os.name == 'nt' else '') + self.env['PATH']
        self.harness = self.base / 'harness.sh'
        self.harness.write_text(
            '#!/bin/sh\n'
            "json_string() { printf '%s' \"$1\" | awk 'BEGIN{printf \"\\\"\"}{if(NR>1)printf \"\\\\n\";gsub(/\\\\/,\"\\\\\\\\\");gsub(/\\\"/,\"\\\\\\\"\");gsub(/\\r/,\"\");gsub(/\\t/,\"\\\\t\");printf \"%s\",$0}END{printf \"\\\"\"}'; }\n"
            "safe_num() { case \"$1\" in ''|*[!0-9]*) printf '0';; *) printf '%s' \"$1\";; esac; }\n"
            "uptime_seconds() { printf '10'; }\n"
            "log() { :; }\n"
            '. "$FW_CONTROL"\n'
            '"$@"\n',
            newline='\n',
        )
        self.harness.chmod(0o755)
        self.env['FW_CONTROL'] = (self.root / 'usr/lib/owrt-remote/firmware-control.sh').as_posix()

    def make_shims(self):
        self.shim('owut', (
            '#!/bin/sh\n'
            'case "$1" in\n'
            '  check) cat "$FIXTURE/owut-check.json" >"$2" ;;\n'
            '  download) cp "$FIXTURE/image.bin" "$2"; cat "$FIXTURE/owut-download.json" >"$3" ;;\n'
            '  list-installed) cat "$FIXTURE/packages.txt" >"$2" ;;\n'
            'esac\n'
        ))
        self.shim('sysupgrade', (
            '#!/bin/sh\n'
            'case "$1" in\n'
            '  -l) cat "$OWRT_FIRMWARE_ROOT/etc/sysupgrade.conf" 2>/dev/null ;;\n'
            '  *) exit 0 ;;\n'
            'esac\n'
        ))
        self.shim('uci', (
            '#!/bin/sh\n'
            'case "$1" in export) cat "$FIXTURE/config.uci" ;; import) cat >/dev/null ;; esac\n'
        ))
        self.shim('opkg', '#!/bin/sh\nexit 0\n')
        self.shim('ubus', '#!/bin/sh\necho "$*" >>"$UBUSLOG"\nexit 0\n')
        parser = self.bin / 'jsonfilter.py'
        parser.write_text(
            'import json,sys\n'
            'a=sys.argv\n'
            'v=json.load(open(a[a.index("-i")+1],encoding="utf-8"))\n'
            'e=a[a.index("-e")+1]\n'
            'if e.startswith("@."):\n'
            '    cur=v\n'
            '    for p in e[2:].split("."):\n'
            '        if isinstance(cur,dict) and p in cur: cur=cur[p]\n'
            '        else: cur=None; break\n'
            '    print("" if cur is None else (cur if not isinstance(cur,(dict,list)) else json.dumps(cur)))\n'
            'else:\n'
            '    print(json.dumps(v))\n'
        )
        import shlex
        self.shim('jsonfilter', '#!/bin/sh\nexec ' + shlex.quote(Path(os.sys.executable).as_posix()) + ' ' + shlex.quote(parser.as_posix()) + ' "$@"\n')

    def shim(self, name, content):
        target = self.bin / name
        target.write_text(content, encoding='utf-8', newline='\n')
        target.chmod(0o755)

    def dispatch(self, command):
        response = self.base / 'response.json'
        response.write_text(json.dumps({'firmware_command': command}), newline='\n')
        return subprocess.run([SH, self.harness, 'firmware_control_dispatch', response.as_posix()],
                              env=self.env, capture_output=True, encoding='utf-8', timeout=30)

    def worker(self, cid, action, sha=None):
        args = [SH, self.harness, 'firmware_control_worker', cid, action]
        if sha:
            args.append(sha)
        return subprocess.run(args, env=self.env, capture_output=True, encoding='utf-8', timeout=30)

    def result(self):
        return json.loads((self.root / 'etc/owrt-remote/firmware/result.json').read_text())

    def ubus_calls(self):
        return self.ubuslog.read_text().split() if self.ubuslog.exists() else []

    def command(self, action, cid='a' * 32, sha=None):
        cmd = {'id': cid, 'action': action}
        if sha:
            cmd['parameters'] = {'sha256': sha}
        return cmd

    def do_action(self, action, cid, sha=None):
        self.dispatch(self.command(action, cid, sha))
        return self.worker(cid, action, sha)

    # --- tests --------------------------------------------------------------

    def test_dispatch_rejects_bad_id(self):
        result = self.dispatch({'id': 'nothex', 'action': 'check'})
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'etc/owrt-remote/firmware/result.json').exists())

    def test_dispatch_rejects_bad_action(self):
        result = self.dispatch(self.command('exec'))
        self.assertNotEqual(result.returncode, 0)

    def test_dispatch_commit_requires_sha(self):
        result = self.dispatch(self.command('commit'))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.ubus_calls(), [])

    def test_dispatch_claims_and_spawns(self):
        result = self.dispatch(self.command('check'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.result()['status'], 'running')
        self.assertIn('firmware-control-worker', ' '.join(self.ubus_calls()))

    def test_dispatch_idempotent(self):
        self.dispatch(self.command('check'))
        result = self.dispatch(self.command('check'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len([c for c in self.ubus_calls() if 'firmware-control-worker' in c]), 1)

    def test_worker_check_reports_success(self):
        self.dispatch(self.command('check', cid='b' * 32))
        result = self.worker('b' * 32, 'check')
        self.assertEqual(result.returncode, 0, result.stderr)
        r = self.result()
        self.assertEqual(r['status'], 'succeeded')
        self.assertEqual(r['phase'], 'prepared')

    def test_full_flow_via_control(self):
        self.do_action('check', 'a' * 32)
        self.do_action('prepare', 'b' * 32)
        self.do_action('stage', 'c' * 32)
        r = self.do_action('commit', 'd' * 32, sha=self.image_sha)
        final = self.result()
        self.assertEqual(final['action'], 'commit')
        self.assertEqual(final['phase'], 'install-outcome-unknown')
        self.assertEqual(final['rc'], 1)  # sysupgrade returned -> unknown, not a silent retry


if __name__ == '__main__':
    unittest.main()
