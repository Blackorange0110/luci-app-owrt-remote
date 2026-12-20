"""Tests for Stage 7: MAC Integrity, Mesh Monitor, and optional ImageBuilder."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'vps'))
sys.path.insert(0, str(ROOT / 'imagebuilder'))
import fleet_integrity as fi  # noqa: E402
import build_custom_image as bci  # noqa: E402


class Stage7MacMeshImagebuilderTests(unittest.TestCase):
    def test_mac_duplicate_detection_filters_placeholders_and_classifies_segments(self):
        obs = [
            # Same segment conflict -> CRITICAL
            {'router_id': 'r1', 'ifname': 'br-lan', 'mac': '8c:de:f9:bf:49:87', 'addr_assign_type': 0, 'segment': 'lan1'},
            {'router_id': 'r2', 'ifname': 'br-lan', 'mac': '8C:DE:F9:BF:49:87', 'addr_assign_type': 0, 'segment': 'lan1'},
            # Cross segment conflict -> WARNING
            {'router_id': 'r3', 'ifname': 'wan', 'mac': '00:11:22:33:44:55', 'addr_assign_type': 0, 'segment': 'segA'},
            {'router_id': 'r4', 'ifname': 'wan', 'mac': '00:11:22:33:44:55', 'addr_assign_type': 0, 'segment': 'segB'},
            # Known risk -> KNOWN
            {'router_id': 'r5', 'ifname': 'br-lan', 'mac': '00:0c:43:26:60:e8', 'addr_assign_type': 0, 'segment': 'segC'},
            {'router_id': 'r6', 'ifname': 'br-lan', 'mac': '00:0c:43:26:60:e8', 'addr_assign_type': 0, 'segment': 'segC'},
            # Filtered placeholders / random / locally administered
            {'router_id': 'r1', 'ifname': 'wl1-mesh0', 'mac': '02:11:22:33:44:55', 'addr_assign_type': 3, 'segment': 'lan1'},
            {'router_id': 'r2', 'ifname': 'wl1-mesh0', 'mac': '02:11:22:33:44:55', 'addr_assign_type': 3, 'segment': 'lan1'},
            {'router_id': 'r3', 'ifname': 'eth1', 'mac': 'aa:bb:cc:dd:ee:ff', 'addr_assign_type': 1, 'segment': 'segA'},
            {'router_id': 'r4', 'ifname': 'eth1', 'mac': 'aa:bb:cc:dd:ee:ff', 'addr_assign_type': 1, 'segment': 'segA'},
        ]
        groups = {g['mac']: g for g in fi.detect_mac_duplicates(obs, known_groups=['00:0c:43:26:60:e8'])}
        self.assertEqual(groups['8c:de:f9:bf:49:87']['severity'], 'CRITICAL')
        self.assertEqual(groups['00:11:22:33:44:55']['severity'], 'WARNING')
        self.assertEqual(groups['00:0c:43:26:60:e8']['severity'], 'KNOWN')
        self.assertNotIn('02:11:22:33:44:55', groups)
        self.assertNotIn('aa:bb:cc:dd:ee:ff', groups)

    def test_imagebuilder_defaults_exclude_podkop_and_tailscale_until_opted_in(self):
        data = bci.load_profiles()
        self.assertEqual(len(data['profiles']), 10)
        raw_text = (ROOT / 'imagebuilder/profiles.example.json').read_text(encoding='utf-8')
        for private_marker in ('141.133.200.4', '85.198.98.60', 'alex-pusking', 'feelgood-2'):
            self.assertNotIn(private_marker, raw_text)

        args_default = bci.build_make_args('netis_nx31', profiles_data=data)
        pkg_arg = next(a for a in args_default if a.startswith('PACKAGES='))
        self.assertNotIn('podkop', pkg_arg)
        self.assertNotIn('tailscale', pkg_arg)

        args_opt = bci.build_make_args('netis_nx31', profiles_data=data, include_tailscale=True, include_podkop=True, exclude_packages=['jq'])
        pkg_arg_opt = next(a for a in args_opt if a.startswith('PACKAGES='))
        self.assertIn('tailscale', pkg_arg_opt)
        self.assertIn('podkop-engine', pkg_arg_opt)
        self.assertNotIn('jq', pkg_arg_opt)

    def test_imagebuilder_sha256sums_verification(self):
        with tempfile.TemporaryDirectory() as td:
            img = Path(td) / 'openwrt-test-sysupgrade.bin'
            img.write_bytes(b'firmware-bytes')
            digest = hashlib.sha256(b'firmware-bytes').hexdigest()
            sums = Path(td) / 'SHA256SUMS'
            sums.write_text(f'{digest} *openwrt-test-sysupgrade.bin\n', encoding='utf-8')
            self.assertEqual(bci.verify_sha256sums(img, sums), digest)
            img.write_bytes(b'tampered')
            with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
                bci.verify_sha256sums(img, sums)

    def test_mesh_and_mac_sh_has_no_base64_and_no_mtd_reads(self):
        sh_text = (ROOT / 'files/usr/lib/owrt-remote/mesh_and_mac.sh').read_text(encoding='utf-8')
        self.assertNotIn('base64', sh_text)
        self.assertNotIn('/dev/mtd', sh_text)
        self.assertIn('ESTAB', sh_text)


if __name__ == '__main__':
    unittest.main()
