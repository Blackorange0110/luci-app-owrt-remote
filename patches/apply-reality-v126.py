# СЕКРЕТЫ ВЫНЕСЕНЫ: ключи Reality заменены плейсхолдерами.
# Подставь реальные значения из KeePass/env перед применением.
#!/usr/bin/env python3
"""Patch owrt-remote-hub.py (v126) to add VLESS+Reality transport.

Adds 'reality' to server_transport_settings / client_transport_settings,
pins the server listen port to --listen-port (8443, behind the nginx SNI-mux)
instead of the per-router vless_port, and carries the Reality constants into
the OpenWrt config payload + UCI lines. Idempotent: every replacement asserts
an exact occurrence count and a pre-patch guard refuses a double patch."""
import shutil, sys

P = "/opt/owrt-remote/owrt-remote-hub.py"
s = open(P, encoding="utf-8").read()

# Guard: refuse to double-patch.
if "REALITY_PRIVATE_KEY = " in s and "security not in {'','none','tls','reality'}" in s:
    print("ABORT: already patched (reality present)")
    sys.exit(1)

PRIV = "<REALITY_PRIVATE_KEY>"
PUB  = "<REALITY_PUBLIC_KEY>"
SID  = "<REALITY_SHORT_ID>"

def apply(old, new, expected, label):
    global s
    n = s.count(old)
    if n != expected:
        print("ABORT %s: expected %d occurrences, found %d" % (label, expected, n))
        sys.exit(1)
    s = s.replace(old, new)
    print("ok %s: %d" % (label, n))

# 1. Server listen port default: 8445 -> 8443 (xray sits behind the nginx
#    SNI-mux on 443; the mux forwards status.example.com to 127.0.0.1:8443).
apply(
    'DEFAULT_VLESS_PORT = int(os.environ.get("OWRT_REMOTE_VLESS_PORT", "8445"))',
    'DEFAULT_VLESS_PORT = int(os.environ.get("OWRT_REMOTE_VLESS_PORT", "8443"))',
    1, "vless port default 8443",
)

# 2. Reality constants (env-overridable), right after DEFAULT_VLESS_PORT.
CONST_MARKER = 'DEFAULT_VLESS_PORT = int(os.environ.get("OWRT_REMOTE_VLESS_PORT", "8443"))'
CONST_BLOCK = CONST_MARKER + '''

# VLESS+Reality selfSNI transport (2026-12-02). The steal target is the local
# camouflage TLS server on 9443 (status.example.com). Routers present the
# camouflage SNI, so a non-Reality probe is forwarded to a normal-looking site.
REALITY_PRIVATE_KEY = os.environ.get("OWRT_REMOTE_REALITY_PRIVATE_KEY", "%s")
REALITY_PUBLIC_KEY = os.environ.get("OWRT_REMOTE_REALITY_PUBLIC_KEY", "%s")
REALITY_SHORT_ID = os.environ.get("OWRT_REMOTE_REALITY_SHORT_ID", "%s")
REALITY_SNI = os.environ.get("OWRT_REMOTE_REALITY_SNI", "status.example.com")
REALITY_TARGET = os.environ.get("OWRT_REMOTE_REALITY_TARGET", "127.0.0.1:9443")
REALITY_FINGERPRINT = os.environ.get("OWRT_REMOTE_REALITY_FINGERPRINT", "firefox")
REALITY_SPIDER_X = os.environ.get("OWRT_REMOTE_REALITY_SPIDER_X", "/")''' % (PRIV, PUB, SID)
apply(CONST_MARKER, CONST_BLOCK, 1, "reality constants")

# 3. Server transport settings: add reality.
apply('''def server_transport_settings(security=''):
    if security not in {'','none','tls'}:raise ValueError('Неизвестный транспорт Xray')
    if security=='none': raise ValueError('v126 поддерживает только TLS.')
    cert = os.environ.get('OWRT_REMOTE_REVERSE_TLS_CERT') or os.environ.get('OWRT_REMOTE_TLS_CERT') or '/etc/owrt-remote/tls/fullchain.pem'
    key = os.environ.get('OWRT_REMOTE_REVERSE_TLS_KEY') or os.environ.get('OWRT_REMOTE_TLS_KEY') or '/etc/owrt-remote/tls/privkey.pem'
    if not Path(cert).is_file() or not Path(key).is_file():
        raise ValueError('Нужен сертификат reverse TLS: OWRT_REMOTE_REVERSE_TLS_CERT/KEY')
    return {'security': 'tls', 'tlsSettings': {'minVersion': '1.2', 'certificates': [{'certificateFile': cert, 'keyFile': key}]}}''',
'''def server_transport_settings(security=''):
    if security not in {'','none','tls','reality'}:raise ValueError('Неизвестный транспорт Xray')
    if security=='none': raise ValueError('v126 поддерживает TLS/Reality.')
    if security=='reality':
        return {'security': 'reality', 'realitySettings': {
            'show': False, 'xver': 0,
            'dest': REALITY_TARGET,
            'serverNames': [REALITY_SNI],
            'privateKey': REALITY_PRIVATE_KEY,
            'maxTimeDiff': 0,
            'shortIds': [REALITY_SHORT_ID],
        }}
    cert = os.environ.get('OWRT_REMOTE_REVERSE_TLS_CERT') or os.environ.get('OWRT_REMOTE_TLS_CERT') or '/etc/owrt-remote/tls/fullchain.pem'
    key = os.environ.get('OWRT_REMOTE_REVERSE_TLS_KEY') or os.environ.get('OWRT_REMOTE_TLS_KEY') or '/etc/owrt-remote/tls/privkey.pem'
    if not Path(cert).is_file() or not Path(key).is_file():
        raise ValueError('Нужен сертификат reverse TLS: OWRT_REMOTE_REVERSE_TLS_CERT/KEY')
    return {'security': 'tls', 'tlsSettings': {'minVersion': '1.2', 'certificates': [{'certificateFile': cert, 'keyFile': key}]}}''',
1, "server transport reality")

# 4. Client transport settings: add reality.
apply('''def client_transport_settings(host,security=''):
    if security not in {'','none','tls'}:raise ValueError('Неизвестный транспорт Xray')
    if security=='none': raise ValueError('v126 поддерживает только TLS.')
    return {'network': 'tcp', 'security': 'tls', 'tlsSettings': {
        'serverName': os.environ.get('OWRT_REMOTE_REVERSE_TLS_SERVER_NAME') or os.environ.get('OWRT_REMOTE_TLS_SERVER_NAME') or host,
        'allowInsecure': False, 'minVersion': '1.2'}}''',
'''def client_transport_settings(host,security=''):
    if security not in {'','none','tls','reality'}:raise ValueError('Неизвестный транспорт Xray')
    if security=='none': raise ValueError('v126 поддерживает TLS/Reality.')
    if security=='reality':
        return {'network': 'tcp', 'security': 'reality', 'realitySettings': {
            'serverName': REALITY_SNI,
            'publicKey': REALITY_PUBLIC_KEY,
            'shortId': REALITY_SHORT_ID,
            'fingerprint': REALITY_FINGERPRINT,
            'spiderX': REALITY_SPIDER_X,
        }}
    return {'network': 'tcp', 'security': 'tls', 'tlsSettings': {
        'serverName': os.environ.get('OWRT_REMOTE_REVERSE_TLS_SERVER_NAME') or os.environ.get('OWRT_REMOTE_TLS_SERVER_NAME') or host,
        'allowInsecure': False, 'minVersion': '1.2'}}''',
1, "client transport reality")

# 5. Server inbound listen: use the fixed --listen-port (8443) instead of the
#    per-router vless_port, which is the client-facing port (443) behind nginx.
apply(
    "        clients = listener(dict(row).get('vless_port') or listen_port,dict(row).get('transport_security') or '')['settings']['clients']",
    "        clients = listener(listen_port,dict(row).get('transport_security') or '')['settings']['clients']",
    1, "listener uses listen_port",
)

# 6. Config payload: carry Reality fields for the OpenWrt agent.
apply(
    "    transport=client_transport_settings(effective_vps_host,dict(row).get('transport_security') or '')",
    "    transport=client_transport_settings(effective_vps_host,dict(row).get('transport_security') or '')\n    _rs = transport.get('realitySettings') or {}",
    1, "payload transport+_rs",
)
apply(
    '        "transport_security": transport[\'security\'],\n        "tls_server_name": transport.get(\'tlsSettings\', {}).get(\'serverName\', effective_vps_host),',
    '        "transport_security": transport[\'security\'],\n        "tls_server_name": transport.get(\'tlsSettings\', {}).get(\'serverName\', effective_vps_host),\n        "reality_server_name": _rs.get(\'serverName\', \'\'),\n        "reality_public_key": _rs.get(\'publicKey\', \'\'),\n        "reality_short_id": _rs.get(\'shortId\', \'\'),\n        "reality_fingerprint": _rs.get(\'fingerprint\', \'\'),\n        "reality_spider_x": _rs.get(\'spiderX\', \'/\'),',
    1, "payload reality fields",
)

# 7. UCI lines: write the Reality fields onto the router.
apply(
    '        f"uci set owrtremote.main.transport_security=\'{payload[\'transport_security\']}\'",\n        f"uci set owrtremote.main.tls_server_name=\'{sh_quote(payload[\'tls_server_name\'])}\'",',
    '        f"uci set owrtremote.main.transport_security=\'{payload[\'transport_security\']}\'",\n        f"uci set owrtremote.main.tls_server_name=\'{sh_quote(payload[\'tls_server_name\'])}\'",\n        f"uci set owrtremote.main.reality_server_name=\'{sh_quote(payload[\'reality_server_name\'])}\'",\n        f"uci set owrtremote.main.reality_public_key=\'{sh_quote(payload[\'reality_public_key\'])}\'",\n        f"uci set owrtremote.main.reality_short_id=\'{sh_quote(payload[\'reality_short_id\'])}\'",\n        f"uci set owrtremote.main.reality_fingerprint=\'{sh_quote(payload[\'reality_fingerprint\'])}\'",\n        f"uci set owrtremote.main.reality_spider_x=\'{sh_quote(payload[\'reality_spider_x\'])}\'",',
    1, "uci reality lines",
)

shutil.copy2(P, P + ".pre-reality-v126")
open(P, "w", encoding="utf-8").write(s)
print("written", P, "backup", P + ".pre-reality-v126")
