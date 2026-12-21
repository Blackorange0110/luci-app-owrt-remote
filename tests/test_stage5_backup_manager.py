"""Tests for Stage 5: Backup Manager (SHA-256 + tar readability + coverage)."""
import io
from pathlib import Path
import sqlite3
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'vps'))
import backup_manager as bm  # noqa: E402


class Stage5BackupManagerTests(unittest.TestCase):
    def _make_tar_gz(self, path):
        with tarfile.open(path, 'w:gz') as tf:
            data = b'config remote main\n'
            info = tarfile.TarInfo('etc/config/owrtremote')
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))

    def test_valid_backup_archive_passes_sha_and_tar_checks(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'ok.tar.gz'
            self._make_tar_gz(p)
            res = bm.verify_backup_archive(p)
            self.assertEqual(res['status'], bm.STATUS_OK)
            self.assertTrue(res['sha_ok'])
            self.assertTrue(res['tar_ok'])
            self.assertEqual(res['file_count'], 1)

    def test_mesh3_truncated_archive_with_matching_sha_is_unreadable(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'mesh3-truncated.tar.gz'
            self._make_tar_gz(p)
            raw = p.read_bytes()
            p.write_bytes(raw[: max(10, len(raw) // 2)])
            matching_sha = bm.compute_sha256(p)

            res = bm.verify_backup_archive(p, expected_sha256=matching_sha)
            self.assertTrue(res['sha_ok'])
            self.assertFalse(res['tar_ok'])
            self.assertEqual(res['status'], bm.STATUS_UNREADABLE)

    def test_sha_mismatch_is_detected(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'badsha.tar.gz'
            self._make_tar_gz(p)
            res = bm.verify_backup_archive(p, expected_sha256='0' * 64)
            self.assertFalse(res['sha_ok'])
            self.assertEqual(res['status'], bm.STATUS_SHA_MISMATCH)

    def test_coverage_reports_ok_unreadable_stale_and_missing(self):
        with tempfile.TemporaryDirectory() as td:
            conn = sqlite3.connect(':memory:')
            conn.row_factory = sqlite3.Row

            ok_p = Path(td) / 'ok.tar.gz'
            self._make_tar_gz(ok_p)
            bm.register_backup_artifact(conn, 'mesh-2', ok_p, created_at=10000)

            stale_p = Path(td) / 'stale.tar.gz'
            self._make_tar_gz(stale_p)
            bm.register_backup_artifact(conn, 'alex-pusking', stale_p, created_at=100)

            bad_p = Path(td) / 'bad.tar.gz'
            self._make_tar_gz(bad_p)
            bad_p.write_bytes(bad_p.read_bytes()[:12])
            bm.register_backup_artifact(conn, 'mesh-3', bad_p, created_at=10000)

            cov = {
                item['router_id']: item['status']
                for item in bm.get_backup_coverage(
                    conn, ['mesh-2', 'alex-pusking', 'mesh-3', 'initech'], now_ts=10500, max_age_s=1000
                )
            }
            self.assertEqual(cov['mesh-2'], bm.STATUS_OK)
            self.assertEqual(cov['alex-pusking'], bm.STATUS_STALE)
            self.assertEqual(cov['mesh-3'], bm.STATUS_UNREADABLE)
            self.assertEqual(cov['initech'], bm.STATUS_MISSING)

    def test_client_backup_sh_and_installers(self):
        sh_text = (ROOT / 'files/usr/lib/owrt-remote/backup.sh').read_text(encoding='utf-8')
        self.assertIn('sysupgrade -k -b', sh_text)
        self.assertIn('tar -tzf', sh_text)
        self.assertIn('backup.sh', (ROOT / 'install.sh').read_text(encoding='utf-8'))
        self.assertIn('backup.sh', (ROOT / 'uninstall.sh').read_text(encoding='utf-8'))

    def test_rotation_keeps_initial_and_last_five(self):
        with tempfile.TemporaryDirectory() as td:
            conn = sqlite3.connect(':memory:')
            conn.row_factory = sqlite3.Row
            paths = []
            for idx in range(7):
                p = Path(td) / f'bak-{idx}.tar.gz'
                self._make_tar_gz(p)
                paths.append(p)
                kind = 'auto_initial' if idx == 0 else 'auto_periodic'
                bm.register_backup_artifact(conn, 'r-rot', p, kind=kind, created_at=1000 + idx * 10, keep_last=5)
            items = bm.get_router_backups(conn, 'r-rot')
            kept_kinds_ts = [(it['kind'], it['created_at']) for it in items]
            self.assertEqual(len(items), 6)  # auto_initial + 5 newest
            self.assertIn(('auto_initial', 1000), kept_kinds_ts)
            self.assertFalse(paths[1].exists())
            self.assertTrue(paths[0].exists())
            self.assertTrue(paths[6].exists())

    def test_check_or_decide_auto_backup_does_not_repeat_on_healthy_backup(self):
        with tempfile.TemporaryDirectory() as td:
            conn = sqlite3.connect(':memory:')
            conn.row_factory = sqlite3.Row
            self.assertEqual(bm.check_or_decide_auto_backup(conn, 'r-auto', now_ts=1000), 'auto_initial')

            p = Path(td) / 'init.tar.gz'
            self._make_tar_gz(p)
            bm.register_backup_artifact(conn, 'r-auto', p, kind='auto_initial', created_at=1000)

            # Immediately and within 24h: no new backup needed
            self.assertIsNone(bm.check_or_decide_auto_backup(conn, 'r-auto', now_ts=1060))
            self.assertIsNone(bm.check_or_decide_auto_backup(conn, 'r-auto', now_ts=5000))

            # After 25h (< 7d): verifies archive and records periodic_verify, still no new backup
            self.assertIsNone(bm.check_or_decide_auto_backup(conn, 'r-auto', now_ts=1000 + 90000))
            chk = conn.execute("select check_kind, result from backup_checks order by id desc limit 1").fetchone()
            self.assertEqual((chk['check_kind'], chk['result']), ('periodic_verify', bm.STATUS_OK))

            # After 8 days (>= 7d): triggers periodic refresh
            self.assertEqual(
                bm.check_or_decide_auto_backup(conn, 'r-auto', now_ts=1000 + 8 * 86400),
                'auto_periodic',
            )


if __name__ == '__main__':
    unittest.main()
