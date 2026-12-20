"""Regression tests for Stage 2: universal configuration and modular core."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Stage2ModularCoreTests(unittest.TestCase):
    def test_default_uci_config_supports_universal_modes_and_legacy_fields(self):
        cfg = (ROOT / 'files/etc/config/owrtremote').read_text(encoding='utf-8')
        self.assertIn("option deployment_mode 'standalone'", cfg)
        self.assertIn("option ui_level 'basic'", cfg)
        self.assertIn("option modules_enabled 'core health backup'", cfg)
        # Legacy fields remain intact for backward compatibility
        for legacy in ('hub_url', 'vps_host', 'vless_uuid', 'wan_direct'):
            self.assertIn(f"option {legacy} ", cfg)

    def test_modules_and_channels_helpers_present_and_safe(self):
        modules_sh = (ROOT / 'files/usr/lib/owrt-remote/modules.sh').read_text(encoding='utf-8')
        self.assertIn('OWRT_ALL_MODULES=', modules_sh)
        self.assertIn('modules_status_json()', modules_sh)

        channels_sh = (ROOT / 'files/usr/lib/owrt-remote/channels.sh').read_text(encoding='utf-8')
        self.assertIn('channel_validate_known_hosts()', channels_sh)
        self.assertIn('channels_status_json()', channels_sh)
        self.assertNotIn('dbclient -y', channels_sh)

        agent = (ROOT / 'files/usr/sbin/owrt-remote').read_text(encoding='utf-8')
        self.assertIn('"deployment_mode":', agent)
        self.assertIn('modules_status_json', agent)
        self.assertIn('channels_status_json', agent)

    def test_install_sh_has_no_mandatory_wol_or_coreutils_file_manager_deps(self):
        install_sh = (ROOT / 'install.sh').read_text(encoding='utf-8')
        self.assertIn('OWRT_INSTALL_WOL:-0', install_sh)
        self.assertNotIn('file manager dependency unavailable', install_sh)
        self.assertIn('usr/lib/owrt-remote/modules.sh', install_sh)
        self.assertIn('usr/lib/owrt-remote/channels.sh', install_sh)

        uninstall_sh = (ROOT / 'uninstall.sh').read_text(encoding='utf-8')
        self.assertIn('usr/lib/owrt-remote/modules.sh', uninstall_sh)
        self.assertIn('usr/lib/owrt-remote/channels.sh', uninstall_sh)

    def test_no_hardcoded_hub_port_8088_or_locked_repo_urls(self):
        enable_https = (ROOT / 'vps/enable-https.sh').read_text(encoding='utf-8')
        self.assertIn('HUB_PORT="${OWRT_REMOTE_PORT:-8088}"', enable_https)
        self.assertNotIn('127.0.0.1:8088', enable_https)

        log_maint = (ROOT / 'vps/log-maintenance.py').read_text(encoding='utf-8')
        self.assertIn('OWRT_REMOTE_PORT', log_maint)
        self.assertNotIn('127.0.0.1:8088', log_maint)

        panel_upd = (ROOT / 'files/usr/lib/owrt-remote/panel-update.sh').read_text(encoding='utf-8')
        self.assertIn('OWRT_PANEL_UPDATE_RAW', panel_upd)
        self.assertIn('OWRT_PANEL_UPDATE_API', panel_upd)


if __name__ == '__main__':
    unittest.main()
