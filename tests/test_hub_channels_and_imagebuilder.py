import py_compile
import sqlite3
import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
HUB_PY = REPO_ROOT / "vps" / "owrt-remote-hub.py"
if str(REPO_ROOT / "vps") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "vps"))

import upgrade_manager  # noqa: E402


class HubChannelsAndImageBuilderTests(unittest.TestCase):
    def test_hub_compiles_cleanly(self):
        py_compile.compile(str(HUB_PY), doraise=True)

    def test_list_upgrade_jobs_without_router_id(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        upgrade_manager.init_upgrade_db(conn)
        job = upgrade_manager.create_upgrade_job(conn, "r1", source_kind="url", target_version="25.12.6")
        items = upgrade_manager.list_upgrade_jobs(conn)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], job["job_id"])

    def test_ui_and_api_markers_present(self):
        text = HUB_PY.read_text(encoding="utf-8")
        for marker in (
            'data-hub-action="channels"',
            "window.openHubChannelsModal",
            "/channels/apply",
            "fwIbGenBtn",
            "/firmware/imagebuilder",
            "data-podkop-heal",
            "/podkop-heal",
            "Перезагрузки (boot_id):",
            "ensure_hub_router_ssh_key",
        ):
            self.assertIn(marker, text, f"Missing marker: {marker}")

    def test_out_of_box_hub_ssh_key_provisioning(self):
        vps_inst = (REPO_ROOT / "vps" / "install.sh").read_text(encoding="utf-8")
        self.assertIn("hub_router_ed25519", vps_inst)
        hub_text = HUB_PY.read_text(encoding="utf-8")
        self.assertIn("/etc/dropbear/authorized_keys", hub_text)


if __name__ == "__main__":
    unittest.main()
