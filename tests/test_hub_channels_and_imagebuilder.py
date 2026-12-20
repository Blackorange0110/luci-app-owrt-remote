import py_compile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
HUB_PY = REPO_ROOT / "vps" / "owrt-remote-hub.py"


class HubChannelsAndImageBuilderTests(unittest.TestCase):
    def test_hub_compiles_cleanly(self):
        py_compile.compile(str(HUB_PY), doraise=True)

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
        ):
            self.assertIn(marker, text, f"Missing marker: {marker}")


if __name__ == "__main__":
    unittest.main()
