"""Tests for Stage 4: Hardware Health Monitor, 6 fleet scenarios, and Overlay protection."""
from pathlib import Path
import sqlite3
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'vps'))
import hardware_health as hh  # noqa: E402


class Stage4HardwareHealthTests(unittest.TestCase):
    def _sample(self, *, boot_id='b1', mtd=None, ov_pct=20.0, ov_ro=False, ubifs=0, ubi=None, mem_kb=60000):
        return {
            'boot_id': boot_id,
            'mem_available_kb': mem_kb,
            'overlay': {'used_pct': ov_pct, 'read_only': ov_ro},
            'mtd': mtd if mtd is not None else [{'dev': 'mtd9', 'name': 'ubi', 'ecc_failures': 0, 'corrected_bits': 0, 'bad_blocks': 0}],
            'emmc': [],
            'ubi': ubi,
            'ubifs_errors': ubifs,
            'ubi_errors': 0,
        }

    def test_fleet_scenario_1_any_router_static_ecc_is_watch_growing_is_critical(self):
        conn = sqlite3.connect(':memory:')
        conn.row_factory = sqlite3.Row
        s1 = self._sample(boot_id='boot-any-1', mtd=[{'dev': 'mtd9', 'ecc_failures': 3, 'corrected_bits': 10, 'bad_blocks': 0}], ov_pct=17.0)
        v1 = hh.record_health_sample(conn, 'any-router', s1, observed_at=1000)
        self.assertEqual(v1['status'], hh.STATUS_WATCH)

        # Second sample in same boot with no growth stays WATCH
        v2 = hh.record_health_sample(conn, 'any-router', s1, observed_at=2000)
        self.assertEqual(v2['status'], hh.STATUS_WATCH)

        # Third sample with growing ECC becomes CRITICAL and records transition
        s3 = self._sample(boot_id='boot-any-1', mtd=[{'dev': 'mtd9', 'ecc_failures': 5, 'corrected_bits': 12, 'bad_blocks': 0}], ov_pct=17.0)
        v3 = hh.record_health_sample(conn, 'any-router', s3, observed_at=3000)
        self.assertEqual(v3['status'], hh.STATUS_CRITICAL)
        hist = hh.get_router_health_history(conn, 'any-router')
        self.assertEqual(len(hist['transitions']), 1)
        self.assertEqual(hist['transitions'][0]['from_status'], hh.STATUS_WATCH)
        self.assertEqual(hist['transitions'][0]['to_status'], hh.STATUS_CRITICAL)

    def test_fleet_scenario_2_alex_pusking_corrected_bits_no_growth_is_healthy_with_history(self):
        conn = sqlite3.connect(':memory:')
        conn.row_factory = sqlite3.Row
        s = self._sample(boot_id='boot-alex-1', mtd=[{'dev': 'mtd9', 'ecc_failures': 0, 'corrected_bits': 6, 'bad_blocks': 0}], ov_pct=17.0, ubifs=0)
        v = hh.record_health_sample(conn, 'alex-pusking', s, observed_at=1000)
        self.assertEqual(v['status'], hh.STATUS_HEALTHY)
        self.assertIn('corrected_bits=6', v['reason'])

    def test_fleet_scenario_3_mesh2_clean_after_upgrade_is_healthy(self):
        v = hh.evaluate_router_health(self._sample(boot_id='boot-mesh2', ov_pct=15.0, ubifs=0))
        self.assertEqual(v['status'], hh.STATUS_HEALTHY)

    def test_fleet_scenario_4_r2d2_overlay_98_is_critical(self):
        v = hh.evaluate_router_health(self._sample(boot_id='boot-r2d2', ov_pct=98.0))
        self.assertEqual(v['status'], hh.STATUS_CRITICAL)

    def test_fleet_scenario_5_paladin_overlay_91_is_warning(self):
        v = hh.evaluate_router_health(self._sample(boot_id='boot-paladin', ov_pct=91.0))
        self.assertEqual(v['status'], hh.STATUS_WARNING)

    def test_fleet_scenario_6_mesh3_offline_is_offline(self):
        v = hh.evaluate_router_health(None, [{'status': hh.STATUS_HEALTHY}], online=False)
        self.assertEqual(v['effective_status'], hh.STATUS_OFFLINE)

    def test_unknown_when_no_reliable_metrics(self):
        v = hh.evaluate_router_health({'boot_id': 'b1', 'mtd': [], 'emmc': [], 'overlay': {}})
        self.assertEqual(v['status'], hh.STATUS_UNKNOWN)

    def test_health_sh_is_readonly_and_supports_mtd_emmc_and_safe_overlay_audit(self):
        sh_text = (ROOT / 'files/usr/lib/owrt-remote/health.sh').read_text(encoding='utf-8')
        self.assertNotIn('dmesg -c', sh_text)
        self.assertNotIn('logread -c', sh_text)
        self.assertIn('case "$m" in *ro) continue ;; esac', sh_text)
        self.assertIn('/sys/block/mmcblk[0-9]*', sh_text)
        self.assertIn('overlay_audit_json()', sh_text)
        self.assertIn('filesystem_errors_or_readonly', sh_text)


if __name__ == '__main__':
    unittest.main()
