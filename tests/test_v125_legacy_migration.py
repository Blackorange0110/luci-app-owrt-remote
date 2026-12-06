"""Legacy v125 transition is an explicit fail-closed refusal.

The branch used to carry `upgrade-agent.sh` with the signed migration logic. Its
pinned tree (`43bf34af…`) exists only in the upstream history, so the automatic
path was removed: the file now refuses, explains the manual route and exits 2
without any network access. `docs/LEGACY-125-MIGRATION.md` carries the exact
upstream repository, path and commit.
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
AGENT = (ROOT / 'upgrade-agent.sh').read_text(encoding='utf-8').replace('\r\n', '\n')
DOC = (ROOT / 'docs/LEGACY-125-MIGRATION.md').read_text(encoding='utf-8')
UPSTREAM_REV = 'b8a35d95e141e47805f49971fc5863d2ee630537'
UPSTREAM_SHA256 = '5f390ddf384641207767e8d52d314b1d3c09f4a2b85a651f44287d2dbb51cc60'
PINNED = '43bf34af2901addce2a16023fa83287f55d160e5'


def posix_shell():
    shell = shutil.which('sh')
    if shell:
        return shell
    if os.name == 'nt':
        candidate = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Git/usr/bin/sh.exe'
        if candidate.is_file():
            return str(candidate)
    return None


class RefusalSourceTests(unittest.TestCase):
    def test_no_network_and_no_download_tooling(self):
        for marker in ('curl', 'wget', 'https://raw.githubusercontent.com', 'api.github.com'):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, AGENT)
        # Комментарий с закреплённым коммитом остаётся объяснением, а не источником.
        self.assertNotIn("RAW=", AGENT)

    def test_no_installation_logic_is_left(self):
        for marker in ('openssl pkeyutl', 'sha256sum "$ROOT', 'mv -f "$ROOT',
                      'panel-update-public-key.pem', 'rollback-armed'):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, AGENT)

    def test_it_points_at_the_migration_document(self):
        self.assertIn('docs/LEGACY-125-MIGRATION.md', AGENT)
        self.assertIn('exit 2', AGENT)

    def test_it_names_the_upstream_script_and_checksum(self):
        self.assertIn('kzolotarev95/luci-app-owrt-remote', AGENT)
        self.assertIn(UPSTREAM_REV, AGENT)
        self.assertIn(UPSTREAM_SHA256, AGENT)

    def test_migration_document_is_complete(self):
        self.assertIn('kzolotarev95/luci-app-owrt-remote', DOC)
        self.assertIn('upgrade-agent.sh', DOC)
        self.assertIn(UPSTREAM_REV, DOC)
        self.assertIn(UPSTREAM_SHA256, DOC)
        self.assertIn(PINNED, DOC)
        self.assertIn('201 2', DOC)
        for version in ('125 1', '125 2', '125 3', '126 10'):
            with self.subTest(version=version):
                self.assertIn(version, DOC)

    def test_document_states_the_direct_handover_version(self):
        self.assertIn('начиная с `201 2`', DOC)


@unittest.skipUnless(posix_shell(), 'POSIX shell required')
class RefusalBehaviourTests(unittest.TestCase):
    def run_agent(self, panel_version=None):
        temp = tempfile.TemporaryDirectory(prefix='v125-refusal-')
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        if panel_version:
            target = root / 'usr/share/owrt-remote/panel-version'
            target.parent.mkdir(parents=True)
            target.write_text(panel_version + '\n', encoding='utf-8')
        env = dict(os.environ)
        env['OWRT_PANEL_ROOT'] = str(root)
        # Coreutils (cat) live next to the POSIX shell used by the harness.
        env['PATH'] = str(Path(posix_shell()).parent) + os.pathsep + env.get('PATH', '')
        result = subprocess.run([posix_shell(), str(ROOT / 'upgrade-agent.sh')],
                                capture_output=True, text=True, encoding='utf-8',
                                errors='replace', env=env, timeout=30)
        return result, root

    def test_refuses_with_exit_code_two_for_early_v125(self):
        result, root = self.run_agent('125 3')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('ОТКАЗ', result.stderr)
        self.assertIn('docs/LEGACY-125-MIGRATION.md', result.stderr)
        self.assertEqual((root / 'usr/share/owrt-remote/panel-version').read_text(encoding='utf-8'),
                         '125 3\n')

    def test_refuses_the_same_way_for_already_migrated_routers(self):
        result, _ = self.run_agent('201 2')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('201 2', result.stderr)

    def test_refuses_without_a_panel_version_file(self):
        result, root = self.run_agent()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(sorted(p.name for p in root.iterdir()), [])

    def test_does_not_create_a_backup_directory_or_touch_files(self):
        result, root = self.run_agent('125 1')
        self.assertEqual(result.returncode, 2)
        self.assertFalse((root / 'etc/owrt-remote/v125-migration-backup').exists())


if __name__ == '__main__':
    unittest.main()
