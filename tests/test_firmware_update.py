"""Exercise the firmware-update state machine and first-boot recovery with a disposable router tree.

The real shell files run under a POSIX sh against a fake root (OWRT_FIRMWARE_ROOT);
owut/sysupgrade/uci/opkg/jsonfilter are PATH shims, the same technique
test_router_panel_update.py uses for panel-update.sh.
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
FILES = [
    'usr/lib/owrt-remote/firmware-update.sh',
    'usr/lib/owrt-remote/first-boot-recovery.sh',
]
TARGET = '25.12.6'
OP = 'a' * 32


@unittest.skipUnless(SH, 'POSIX shell required')
class FirmwareUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='owrt-firmware-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'router'
        self.bin = self.base / 'bin'
        self.fixture = self.base / 'fixture'
        self.bin.mkdir()
        self.fixture.mkdir()
        for name in FILES:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / 'files' / name).read_bytes())
            target.chmod(0o755)
        self.bootfile = self.base / 'boot_id'
        self.set_boot('boot-a')
        self.image = b'firmware-image-bytes'
        self.image_sha = hashlib.sha256(self.image).hexdigest()
        (self.fixture / 'image.bin').write_bytes(self.image)
        self.packages = ['xray-core', 'owrt-agent']
        (self.fixture / 'packages.txt').write_text('\n'.join(self.packages) + '\n', newline='\n')
        (self.fixture / 'config.uci').write_text('config interface lan\n', newline='\n')
        self.write_owut_check(available=1, target=TARGET)
        self.write_owut_download(sha=self.image_sha, size=len(self.image))
        self.syslog = self.base / 'syslog'
        self.opkglog = self.base / 'opkglog'
        self.ucilog = self.base / 'ucilog'
        self.agentlog = self.base / 'agentlog'
        self.put('etc/init.d/owrt-remote', self.agent_mock())
        self.make_shims()
        self.env = dict(
            os.environ,
            OWRT_FIRMWARE_ROOT=self.root.as_posix(),
            FW_BOOT_ID_FILE=self.bootfile.as_posix(),
            FW_OP_ID=OP,
            FIXTURE=self.fixture.as_posix(),
            SYSLOG=self.syslog.as_posix(),
            OPKGLOG=self.opkglog.as_posix(),
            UCILOG=self.ucilog.as_posix(),
            AGENTLOG=self.agentlog.as_posix(),
            AGENT_RUNNING_OK='1',
        )
        self.env['PATH'] = str(self.bin) + os.pathsep + (str(GIT_BIN) + os.pathsep if os.name == 'nt' else '') + self.env['PATH']

    # --- fixtures and shims -------------------------------------------------

    def put(self, name, data, mode=0o755):
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data, encoding='utf-8', newline='\n')
        target.chmod(mode)

    def set_boot(self, value):
        self.bootfile.write_text(value + '\n', newline='\n')

    def write_owut_check(self, available, target=TARGET):
        (self.fixture / 'owut-check.json').write_text(
            json.dumps({'available': available, 'target': target}),
            newline='\n',
        )

    def write_owut_download(self, sha, size):
        (self.fixture / 'owut-download.json').write_text(
            json.dumps({'downloaded': 1, 'sha256': sha, 'size': size}),
            newline='\n',
        )

    def agent_mock(self):
        return (
            '#!/bin/sh\n'
            'echo "$*" >>"$AGENTLOG"\n'
            'case "$1" in\n'
            '  running) case "${AGENT_RUNNING_OK:-1}" in 1) exit 0 ;; *) exit 1 ;; esac ;;\n'
            '  enable|start) exit 0 ;;\n'
            'esac\n'
        )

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
            '  -v) echo "flash $2" >>"$SYSLOG"; cp "$OWRT_FIRMWARE_ROOT/etc/owrt-remote/firmware/operation.json" "$SYSLOG.at-flash" 2>/dev/null || true; exit 0 ;;\n'
            '  *) exit 0 ;;\n'
            'esac\n'
        ))
        self.shim('uci', (
            '#!/bin/sh\n'
            'case "$1" in\n'
            '  export) cat "$FIXTURE/config.uci" ;;\n'
            '  import) cat >"$UCILOG" ;;\n'
            'esac\n'
        ))
        self.shim('opkg', (
            '#!/bin/sh\n'
            'echo "$*" >>"$OPKGLOG"\n'
            'exit 0\n'
        ))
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
        python = Path(os.sys.executable).as_posix()
        import shlex
        self.shim('jsonfilter', '#!/bin/sh\nexec ' + shlex.quote(python) + ' ' + shlex.quote(parser.as_posix()) + ' "$@"\n')

    def shim(self, name, content):
        target = self.bin / name
        target.write_text(content, encoding='utf-8', newline='\n')
        target.chmod(0o755)

    # --- runners ------------------------------------------------------------

    def run_fw(self, *args):
        return subprocess.run(
            [SH, str(self.root / 'usr/lib/owrt-remote/firmware-update.sh'), *args],
            env=self.env, capture_output=True, encoding='utf-8', timeout=30,
        )

    def run_recovery(self):
        return subprocess.run(
            [SH, str(self.root / 'usr/lib/owrt-remote/first-boot-recovery.sh')],
            env=self.env, capture_output=True, encoding='utf-8', timeout=30,
        )

    def status(self):
        return json.loads((self.root / 'etc/owrt-remote/firmware/status.json').read_text())

    def marker(self):
        return json.loads((self.root / 'etc/owrt-remote/firmware/operation.json').read_text())

    def flash_count(self):
        return self.syslog.read_text().count('flash ') if self.syslog.exists() else 0

    # --- tests --------------------------------------------------------------

    def test_check_not_needed(self):
        self.write_owut_check(available=0)
        result = self.run_fw('check')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.status()['phase'], 'not-needed')
        self.assertFalse((self.root / 'etc/owrt-remote/firmware/operation.json').exists())

    def test_check_available_persists_marker(self):
        result = self.run_fw('check')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.status()['phase'], 'prepared')
        m = self.marker()
        self.assertEqual(m['phase'], 'prepared')
        self.assertEqual(m['target'], TARGET)
        self.assertEqual(m['sha256'], '')  # hash arrives at download, not check
        self.assertEqual(m['op'], OP)

    def test_check_rejects_bad_target(self):
        self.write_owut_check(available=1, target='bad!target')
        result = self.run_fw('check')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.status()['phase'], 'failed')

    def test_prepare_verifies_and_snapshots(self):
        self.run_fw('check')
        result = self.run_fw('prepare')
        self.assertEqual(result.returncode, 0, result.stderr)
        m = self.marker()
        self.assertEqual(m['sha256'], self.image_sha)
        self.assertEqual(m['size'], str(len(self.image)))
        snap = self.root / 'etc/owrt-remote/firmware/snapshot'
        self.assertTrue((snap / 'complete').exists())
        self.assertEqual((snap / 'packages.txt').read_text().strip().split('\n'), self.packages)

    def test_prepare_rejects_corrupt_image(self):
        self.run_fw('check')
        (self.fixture / 'image.bin').write_bytes(b'tampered')  # declared sha still original
        result = self.run_fw('prepare')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.status()['phase'], 'prepared')  # unchanged by failed prepare

    def test_prepare_rejects_bad_declared_sha(self):
        self.run_fw('check')
        self.write_owut_download(sha='f' * 64, size=len(self.image))
        result = self.run_fw('prepare')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.status()['phase'], 'prepared')

    def test_stage_writes_marker_and_transfer(self):
        self.run_fw('check'); self.run_fw('prepare')
        result = self.run_fw('stage')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.marker()['phase'], 'staged')
        self.assertEqual(self.marker()['boot_before'], 'boot-a')
        conf = (self.root / 'etc/sysupgrade.conf').read_text()
        for entry in ('/etc/uci-defaults/99-owrt-remote-recovery',
                      '/usr/lib/owrt-remote/first-boot-recovery.sh',
                      '/etc/owrt-remote/firmware/operation.json',
                      '/etc/owrt-remote/firmware/snapshot'):
            self.assertIn(entry, conf)
        self.assertTrue((self.root / 'etc/uci-defaults/99-owrt-remote-recovery').exists())

    def test_commit_flips_marker_before_flash(self):
        self.run_fw('check'); self.run_fw('prepare'); self.run_fw('stage')
        result = self.run_fw('commit', self.image_sha)
        self.assertNotEqual(result.returncode, 0)  # sysupgrade returned -> unknown outcome
        at_flash = json.loads(self.syslog.with_name(self.syslog.name + '.at-flash').read_text())
        self.assertEqual(at_flash['phase'], 'install-accepted')
        self.assertTrue(at_flash['accepted_at'])
        self.assertEqual(self.marker()['phase'], 'install-outcome-unknown')
        self.assertEqual(self.flash_count(), 1)

    def test_commit_wrong_sha_refused(self):
        self.run_fw('check'); self.run_fw('prepare'); self.run_fw('stage')
        result = self.run_fw('commit', 'b' * 64)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.marker()['phase'], 'staged')
        self.assertEqual(self.flash_count(), 0)

    def test_commit_idempotent_no_reflash(self):
        self.run_fw('check'); self.run_fw('prepare'); self.run_fw('stage')
        self.run_fw('commit', self.image_sha)
        self.run_fw('commit', self.image_sha)
        self.assertEqual(self.flash_count(), 1)

    def test_cancel_before_commit(self):
        self.run_fw('check'); self.run_fw('prepare'); self.run_fw('stage')
        result = self.run_fw('cancel')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.marker()['phase'], 'cancelled')
        self.assertFalse((self.root / 'tmp/owrt-remote-firmware/stage').exists())

    def test_cancel_refused_after_commit(self):
        self.run_fw('check'); self.run_fw('prepare'); self.run_fw('stage')
        self.run_fw('commit', self.image_sha)
        result = self.run_fw('cancel')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.marker()['phase'], 'install-outcome-unknown')

    def _craft_accepted_marker(self):
        marker = self.root / 'etc/owrt-remote/firmware/operation.json'
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({
            'op': OP, 'boot_before': 'boot-a', 'target': TARGET, 'sha256': self.image_sha,
            'size': str(len(self.image)), 'phase': 'install-accepted',
            'accepted_at': '1000', 'created_at': '900',
        }), newline='\n')
        snap = self.root / 'etc/owrt-remote/firmware/snapshot'
        snap.mkdir(parents=True, exist_ok=True)
        (snap / 'config.uci').write_text((self.fixture / 'config.uci').read_text(), newline='\n')
        (snap / 'packages.txt').write_text((self.fixture / 'packages.txt').read_text(), newline='\n')

    def test_first_boot_recovery_success(self):
        self._craft_accepted_marker()
        self.set_boot('boot-b')
        result = self.run_recovery()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.marker()['phase'], 'success')
        self.assertTrue(self.ucilog.exists())
        installed = self.opkglog.read_text().split() if self.opkglog.exists() else []
        for pkg in self.packages:
            self.assertIn(pkg, installed)
        calls = self.agentlog.read_text()
        self.assertIn('enable', calls)
        self.assertIn('start', calls)
        self.assertIn('running', calls)

    def test_first_boot_same_boot_noop(self):
        self._craft_accepted_marker()
        self.set_boot('boot-a')
        result = self.run_recovery()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.marker()['phase'], 'install-accepted')
        self.assertFalse(self.opkglog.exists())

    def test_first_boot_not_accepted_noop(self):
        self._craft_accepted_marker()
        m = self.root / 'etc/owrt-remote/firmware/operation.json'
        data = json.loads(m.read_text()); data['phase'] = 'staged'
        m.write_text(json.dumps(data), newline='\n')
        self.set_boot('boot-b')
        result = self.run_recovery()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.marker()['phase'], 'staged')

    def test_recovery_agent_failure_marks_required(self):
        self._craft_accepted_marker()
        self.env['AGENT_RUNNING_OK'] = '0'
        self.set_boot('boot-b')
        result = self.run_recovery()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.marker()['phase'], 'recovery-required')


if __name__ == '__main__':
    unittest.main()
