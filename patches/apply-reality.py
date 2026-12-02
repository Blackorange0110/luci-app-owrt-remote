# СЕКРЕТЫ ВЫНЕСЕНЫ: ключи Reality заменены плейсхолдерами.
# Подставь реальные значения из KeePass/env перед применением.
#!/usr/bin/env python3
"""Patch owrt-remote-hub.py: switch the reverse tunnel transport from
VLESS+TLS to VLESS+Reality (selfSNI). Kept idempotent: every replacement is
asserted to happen exactly the expected number of times."""
import shutil, sys

P = "/opt/owrt-remote/owrt-remote-hub.py"
s = open(P, encoding="utf-8").read()

CONST_MARKER = 'DEFAULT_VLESS_PORT = int(os.environ.get("OWRT_REMOTE_VLESS_PORT", "8443"))'
CONST_BLOCK = CONST_MARKER + '''

# Reality selfSNI transport (2026-11-28). Replaces plain VLESS+TLS which the
# DPI can shape. The steal target is the local camouflage TLS server on 9443;
# the SNI the routers present is the camouflage domain, so a non-Reality probe
# is transparently forwarded to a normal-looking website.
REALITY_SNI = os.environ.get("OWRT_REMOTE_REALITY_SNI", "status.example.com")
REALITY_PRIVATE_KEY = os.environ.get("OWRT_REMOTE_REALITY_PRIVATE_KEY", "<REALITY_PRIVATE_KEY>")
REALITY_PUBLIC_KEY = os.environ.get("OWRT_REMOTE_REALITY_PUBLIC_KEY", "<REALITY_PUBLIC_KEY>")
REALITY_SHORT_ID = os.environ.get("OWRT_REMOTE_REALITY_SHORT_ID", "<REALITY_SHORT_ID>")
REALITY_FINGERPRINT = os.environ.get("OWRT_REMOTE_REALITY_FINGERPRINT", "firefox")
REALITY_TARGET = os.environ.get("OWRT_REMOTE_REALITY_TARGET", "127.0.0.1:9443")'''

SERVER_OLD = '''            "streamSettings": {
                "network": "tcp",
                "security": "tls",
                "tlsSettings": {
                    "certificates": [
                        {
                            "certificateFile": "/etc/letsencrypt/live/hub.example.com/fullchain.pem",
                            "keyFile": "/etc/letsencrypt/live/hub.example.com/privkey.pem",
                        },
                    ],
                },
            },'''
SERVER_NEW = '''            "streamSettings": {
                "network": "tcp",
                "security": "reality",
                "realitySettings": {
                    "show": False,
                    "xver": 0,
                    "dest": REALITY_TARGET,
                    "serverNames": [REALITY_SNI],
                    "privateKey": REALITY_PRIVATE_KEY,
                    "maxTimeDiff": 0,
                    "shortIds": [REALITY_SHORT_ID],
                },
            },'''

ROUTER_OLD = '"streamSettings": {"network": "tcp", "security": "tls", "tlsSettings": {"serverName": row["vps_host"], "allowInsecure": False}},'
ROUTER_NEW = '"streamSettings": {"network": "tcp", "security": "reality", "realitySettings": {"serverName": row["vps_host"], "publicKey": REALITY_PUBLIC_KEY, "shortId": REALITY_SHORT_ID, "fingerprint": REALITY_FINGERPRINT, "spiderX": "/"}},'

def apply(old, new, expected, label):
    global s
    n = s.count(old)
    if n != expected:
        print(f"ABORT {label}: expected {expected} occurrences, found {n}")
        sys.exit(1)
    s = s.replace(old, new)
    print(f"ok {label}: {n}")

# Idempotency guard: refuse to double-patch.
if "REALITY_SNI = " in s:
    print("ABORT: already patched (REALITY_SNI present)")
    sys.exit(1)

apply(CONST_MARKER, CONST_BLOCK, 1, "reality constants")
apply(SERVER_OLD, SERVER_NEW, 1, "server inbound streamSettings")
apply(ROUTER_OLD, ROUTER_NEW, 2, "router outbound streamSettings (x2)")

# Loopback-only listen (matches base; ufw never exposes 8443).
apply('def make_server_xray_config(rows, listen_host="0.0.0.0"', 'def make_server_xray_config(rows, listen_host="127.0.0.1"', 1, "server listen_host default")
apply('rx.add_argument("--listen-host", default="0.0.0.0")', 'rx.add_argument("--listen-host", default="127.0.0.1")', 1, "render-xray --listen-host default")

shutil.copy2(P, P + ".pre-reality")
open(P, "w", encoding="utf-8").write(s)
print("written", P, "backup", P + ".pre-reality")
