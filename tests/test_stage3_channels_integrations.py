"""Regression tests for Stage 3: channel reliability, keep.d, and optional Podkop/Tailscale."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Stage3ChannelsIntegrationsTests(unittest.TestCase):
    def test_hotplug_ignores_ifupdate_and_has_no_dead_migration_active(self):
        hp = (ROOT / 'files/etc/hotplug.d/iface/99-owrt-remote').read_text(encoding='utf-8')
        self.assertIn('[ "$ACTION" != ifdown ] && [ "$ACTION" != ifupdate ] || exit 0', hp)
        self.assertNotIn('migration-active', hp)

    def test_sysupgrade_keep_d_preserves_keys_and_tunnels(self):
        keep = (ROOT / 'files/lib/upgrade/keep.d/owrt-remote').read_text(encoding='utf-8').splitlines()
        for expected in (
            '/etc/config/owrtremote',
            '/etc/owrt-remote/',
            '/overlay/owrt-remote/xray-cache/',
            '/root/.ssh/known_hosts',
            '/etc/dropbear/authorized_keys',
            '/etc/dropbear/base-reverse-ed25519',
            '/etc/dropbear/reverse-base-ed25519',
            '/etc/tailscale/',
        ):
            self.assertIn(expected, keep)

    def test_init_script_is_standalone_safe_and_supervises_reverse_ssh_channels(self):
        init_sh = (ROOT / 'files/etc/init.d/owrt-remote').read_text(encoding='utf-8')
        self.assertIn('if [ -n "$(uci_get vps_host \'\')" ] || [ -n "$(uci_get hub_url \'\')" ]; then', init_sh)
        self.assertIn('/usr/sbin/owrt-remote channel-run "$sec"', init_sh)
        self.assertIn('procd_set_param respawn 3600 10 0', init_sh)

    def test_podkop_integration_monitoring_is_strictly_passive(self):
        podkop = (ROOT / 'files/usr/lib/owrt-remote/integrations/podkop.sh').read_text(encoding='utf-8')
        status_block = podkop.split('podkop_heal()', 1)[0]
        self.assertNotIn('/etc/init.d/podkop stop', status_block)
        self.assertNotIn('rm -rf /tmp/sing-box/rulesets', status_block)
        self.assertIn('direct-out', status_block)
        self.assertIn('podkop_heal()', podkop)

    def test_tailscale_integration_is_readonly(self):
        ts = (ROOT / 'files/usr/lib/owrt-remote/integrations/tailscale.sh').read_text(encoding='utf-8')
        self.assertIn('TS_FORCE_NOISE_443=true', ts)
        self.assertNotIn('tailscale up', ts)
        self.assertNotIn('tailscale down', ts)

    def test_installer_and_uninstaller_include_stage3_files(self):
        install_sh = (ROOT / 'install.sh').read_text(encoding='utf-8')
        uninstall_sh = (ROOT / 'uninstall.sh').read_text(encoding='utf-8')
        for rel in (
            'lib/upgrade/keep.d/owrt-remote',
            'usr/lib/owrt-remote/integrations/podkop.sh',
            'usr/lib/owrt-remote/integrations/tailscale.sh',
        ):
            self.assertIn(rel, install_sh)
            self.assertIn(rel, uninstall_sh)


if __name__ == '__main__':
    unittest.main()
