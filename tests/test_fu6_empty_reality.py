"""FU-6 regression: deleting the last Reality router must not leave the old
listener on disk/running, and re-adding a router must restore the first
connection. Managed TLS and mixed TLS/Reality profiles stay intact."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.hub_http_fixture import hub


def vless_inbounds(config):
    return [i for i in config.get("inbounds", []) if i.get("protocol") == "vless"]


def tunnel_tags(config):
    return {i.get("tag") for i in config.get("inbounds", []) if i.get("protocol") == "tunnel"}


def client_ids(inbound):
    return [c.get("id") for c in (inbound.get("settings", {}) or {}).get("clients", [])]


class Fu6EmptyRealityTests(unittest.TestCase):
    def setUp(self):
        self.reality = mock.patch.multiple(
            hub,
            REALITY_SNI="status.example.test",
            REALITY_PRIVATE_KEY="fixture-private",
            REALITY_PUBLIC_KEY="fixture-public",
            REALITY_SHORT_ID="a1b2",
            REALITY_LISTEN_PORT=8443,
        )
        self.reality.start()
        self.addCleanup(self.reality.stop)

    def test_delete_last_reality_router_drops_entries_and_keeps_empty_listener(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(hub, "DEFAULT_REVERSE_TRANSPORT", "reality"), \
                 hub.connect(Path(directory) / "hub.db") as conn:
                hub.init_db(conn)
                router = hub.upsert_router(conn, {"id": "r1", "entry_port": 18081, "vps_host": "hub.example.test"})
                full = hub.make_server_xray_config([router])
                hub.delete_router(conn, "r1")
                empty = hub.make_server_xray_config(hub.list_router_rows(conn))

        listeners = {i["port"]: i for i in vless_inbounds(full)}
        self.assertEqual(set(listeners), {8443})
        self.assertEqual(listeners[8443]["streamSettings"]["security"], "reality")
        self.assertEqual(set(client_ids(listeners[8443])), {router["vless_uuid"], router["ssh_vless_uuid"]})
        self.assertEqual(tunnel_tags(full), {"entry-r1", "ssh-r1"})

        # The single Reality router is gone: no per-router tunnel inbounds and no
        # leftover clients. The restartable Reality listener keeps serving the
        # camouflage fallback while awaiting the next card, and is loopback-only
        # so it requires no reverse-TLS certificate and no UFW rule.
        self.assertEqual(tunnel_tags(empty), set())
        empty_listeners = vless_inbounds(empty)
        self.assertEqual(len(empty_listeners), 1)
        self.assertEqual(empty_listeners[0]["port"], 8443)
        self.assertEqual(empty_listeners[0]["listen"], "127.0.0.1")
        self.assertEqual(empty_listeners[0]["streamSettings"]["security"], "reality")
        self.assertEqual(empty_listeners[0]["settings"]["clients"], [])
        self.assertEqual(hub.reverse_listener_ports(empty), [])

    def test_readd_router_restores_first_connection_with_fresh_credentials(self):
        with tempfile.TemporaryDirectory() as directory, hub.connect(Path(directory) / "hub.db") as conn:
            hub.init_db(conn)
            with mock.patch.object(hub, "DEFAULT_REVERSE_TRANSPORT", "reality"):
                first = hub.upsert_router(conn, {"id": "r1", "entry_port": 18081, "vps_host": "hub.example.test"})
            hub.delete_router(conn, "r1")
            with mock.patch.object(hub, "DEFAULT_REVERSE_TRANSPORT", "reality"):
                fresh = hub.upsert_router(conn, {"id": "r1", "entry_port": 18081, "vps_host": "hub.example.test"})
            config = hub.make_server_xray_config(hub.list_router_rows(conn))

        self.assertNotEqual(fresh["vless_uuid"], first["vless_uuid"])
        self.assertNotEqual(fresh["ssh_vless_uuid"], first["ssh_vless_uuid"])
        listeners = vless_inbounds(config)
        self.assertEqual(len(listeners), 1)
        self.assertEqual(listeners[0]["port"], 8443)
        self.assertEqual(set(client_ids(listeners[0])), {fresh["vless_uuid"], fresh["ssh_vless_uuid"]})
        self.assertEqual(tunnel_tags(config), {"entry-r1", "ssh-r1"})

    def test_deleting_one_of_several_preserves_other_profiles(self):
        with tempfile.TemporaryDirectory() as directory, hub.connect(Path(directory) / "hub.db") as conn:
            hub.init_db(conn)
            tls = hub.upsert_router(conn, {"id": "tls", "entry_port": 18080, "vps_host": "hub.example.test"})
            with mock.patch.object(hub, "DEFAULT_REVERSE_TRANSPORT", "reality"):
                reality = hub.upsert_router(conn, {"id": "reality", "entry_port": 18081, "vps_host": "hub.example.test"})
            with mock.patch.object(hub.Path, "is_file", return_value=True):
                both = hub.make_server_xray_config([tls, reality])
                tls_only = hub.make_server_xray_config([tls])
                reality_only = hub.make_server_xray_config([reality])

        both_listeners = {i["port"]: i for i in vless_inbounds(both)}
        self.assertEqual(set(both_listeners), {8443, 8445})
        self.assertEqual(both_listeners[8445]["streamSettings"]["security"], "tls")
        self.assertEqual(both_listeners[8443]["streamSettings"]["security"], "reality")
        self.assertEqual(tunnel_tags(both), {"entry-tls", "ssh-tls", "entry-reality", "ssh-reality"})

        tls_listeners = {i["port"]: i for i in vless_inbounds(tls_only)}
        self.assertEqual(set(tls_listeners), {8445})
        self.assertEqual(set(client_ids(tls_listeners[8445])), {tls["vless_uuid"], tls["ssh_vless_uuid"]})
        self.assertEqual(tunnel_tags(tls_only), {"entry-tls", "ssh-tls"})

        reality_listeners = {i["port"]: i for i in vless_inbounds(reality_only)}
        self.assertEqual(set(reality_listeners), {8443})
        self.assertEqual(set(client_ids(reality_listeners[8443])), {reality["vless_uuid"], reality["ssh_vless_uuid"]})
        self.assertEqual(tunnel_tags(reality_only), {"entry-reality", "ssh-reality"})

    def test_empty_managed_tls_hub_keeps_restartable_tls_listener(self):
        with tempfile.TemporaryDirectory() as directory, hub.connect(Path(directory) / "hub.db") as conn:
            hub.init_db(conn)
            with mock.patch.object(hub.Path, "is_file", return_value=True):
                config = hub.make_server_xray_config(hub.list_router_rows(conn))
        listeners = vless_inbounds(config)
        self.assertEqual(len(listeners), 1)
        self.assertEqual(listeners[0]["port"], 8445)
        self.assertEqual(listeners[0]["streamSettings"]["security"], "tls")
        self.assertEqual(listeners[0]["settings"]["clients"], [])

    def test_failed_reload_is_reported_as_explicit_warning(self):
        with tempfile.TemporaryDirectory() as directory:
            app = hub.App(Path(directory) / "hub.db", "session-test", "agent-test", "")
            with app.conn() as conn:
                hub.init_db(conn)
                hub.upsert_router(conn, {"id": "main", "entry_port": 18080, "vps_host": "hub.example.test"})
            with mock.patch.object(hub, "reload_vps_xray", side_effect=RuntimeError("simulated restart failure")):
                result = app.remove_router("main")
        self.assertTrue(result["deleted"])
        self.assertTrue(any("Не удалось применить CFG Xray" in warning for warning in result["warnings"]))
        self.assertIn("simulated restart failure", " ".join(result["warnings"]))


if __name__ == "__main__":
    unittest.main()
