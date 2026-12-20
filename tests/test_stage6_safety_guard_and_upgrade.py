"""Tests for Stage 6: Safety Guard (TTL/rollback/breaker) and Universal Upgrade Manager."""
from pathlib import Path
import sqlite3
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'vps'))
import upgrade_manager as um  # noqa: E402


class Stage6SafetyGuardAndUpgradeTests(unittest.TestCase):
    def test_guard_sh_uses_monotonic_uptime_and_hides_confirm_token_from_status(self):
        guard = (ROOT / 'files/usr/lib/owrt-remote/guard.sh').read_text(encoding='utf-8')
        self.assertIn('/proc/uptime', guard)
        self.assertIn('guard_boot_recover()', guard)
        self.assertIn('ROLLBACK_FAILED', guard)
        status_fn = guard.split('guard_status_json()', 1)[1]
        self.assertNotIn('CONFIRM_TOKEN', status_fn)
        self.assertIn('deadline_remaining_s', status_fn)

        init_sh = (ROOT / 'files/etc/init.d/owrt-remote').read_text(encoding='utf-8')
        self.assertIn('guard_boot_recover', init_sh)

    def test_upgrade_preflight_blocks_board_mismatch_unverified_backup_and_mesh_gw_order(self):
        pf_bad_board = um.evaluate_upgrade_preflight(
            {'board_name': 'xiaomi,redmi-router-ax6s'},
            {'board_name': 'netis,nx31'},
            backup_status={'tar_ok': True},
            alt_channels=['hub'],
        )
        self.assertFalse(pf_bad_board['ok'])
        self.assertTrue(any('board_mismatch' in r for r in pf_bad_board['reasons']))

        pf_no_bak = um.evaluate_upgrade_preflight(
            {'board_name': 'xiaomi,redmi-router-ax6s'},
            {'board_name': 'xiaomi,redmi-router-ax6s'},
            backup_status={'tar_ok': False},
            alt_channels=['hub'],
        )
        self.assertFalse(pf_no_bak['ok'])
        self.assertIn('verified_readable_backup_required', pf_no_bak['reasons'])

        pf_mesh_gw = um.evaluate_upgrade_preflight(
            {'board_name': 'xiaomi,redmi-router-ax6s', 'uplink_kind': 'wireless_mesh_backhaul', 'mesh_role': 'gw'},
            {'board_name': 'xiaomi,redmi-router-ax6s'},
            backup_status={'tar_ok': True},
            alt_channels=['hub'],
            mesh_pending_leaves=2,
        )
        self.assertFalse(pf_mesh_gw['ok'])
        self.assertTrue(any('mesh_gateway_order_violation' in r for r in pf_mesh_gw['reasons']))

    def test_sysupgrade_dispatched_never_marks_verified_and_handles_mesh3_timeout(self):
        conn = sqlite3.connect(':memory:')
        conn.row_factory = sqlite3.Row
        pf = um.evaluate_upgrade_preflight(
            {'board_name': 'xiaomi,redmi-router-ax6s'},
            {'board_name': 'xiaomi,redmi-router-ax6s'},
            backup_status={'tar_ok': True},
            alt_channels=['hub'],
        )
        self.assertTrue(pf['ok'])
        job = um.create_upgrade_job(
            conn,
            'feelgood-2-mesh-3',
            source_kind='official',
            target_version='25.12.6',
            image_board='xiaomi,redmi-router-ax6s',
            pre_boot_id='old-boot-1',
            preflight_result=pf,
        )
        state = um.mark_sysupgrade_dispatched(conn, job['job_id'])
        self.assertEqual(state, um.JOB_AWAITING_POSTCHECK)

        # Still offline within window -> stays AWAITING_POSTCHECK
        s_wait = um.evaluate_postcheck(conn, job['job_id'], online=False, wait_elapsed_s=120, max_wait_s=300)
        self.assertEqual(s_wait, um.JOB_AWAITING_POSTCHECK)

        # Exceeded window without returning -> OFFLINE_TIMEOUT (never VERIFIED)
        s_timeout = um.evaluate_postcheck(conn, job['job_id'], online=False, wait_elapsed_s=350, max_wait_s=300)
        self.assertEqual(s_timeout, um.JOB_OFFLINE_TIMEOUT)

    def test_postcheck_verifies_new_boot_id_and_target_version(self):
        conn = sqlite3.connect(':memory:')
        conn.row_factory = sqlite3.Row
        job = um.create_upgrade_job(
            conn,
            'professor',
            target_version='25.12.6',
            image_board='netis,nx31',
            pre_boot_id='boot-1',
            preflight_result={'ok': True},
        )
        um.mark_sysupgrade_dispatched(conn, job['job_id'])
        s_ok = um.evaluate_postcheck(
            conn,
            job['job_id'],
            online=True,
            current_boot_id='boot-2',
            current_version='25.12.6',
        )
        self.assertEqual(s_ok, um.JOB_VERIFIED)


if __name__ == '__main__':
    unittest.main()
