# СЕКРЕТЫ ВЫНЕСЕНЫ: ключи Reality заменены плейсхолдерами.
# Подставь реальные значения из KeePass/env перед применением.
#!/usr/bin/env python3
"""Patch the OWRT agent's render_client_config: VLESS+TLS -> VLESS+Reality.
Applies to the local _agent_extract source tree."""
import sys

P = r"C:\Users\gleb\work\owrt-remote\_agent_extract\usr\sbin\owrt-remote"
s = open(P, encoding="utf-8").read()

OLD = '''      "streamSettings": {
        "network": "tcp",
        "security": "tls",
        "tlsSettings": {
          "serverName": "$(json_escape "$vps_host")",
          "allowInsecure": false
        }$wan_sockopt
      }'''

NEW = '''      "streamSettings": {
        "network": "tcp",
        "security": "reality",
        "realitySettings": {
          "serverName": "$(json_escape "$vps_host")",
          "publicKey": "<REALITY_PUBLIC_KEY>",
          "shortId": "<REALITY_SHORT_ID>",
          "fingerprint": "firefox",
          "spiderX": "/"
        }$wan_sockopt
      }'''

n = s.count(OLD)
if n != 2:
    print(f"ABORT: expected 2 TLS blocks, found {n}")
    sys.exit(1)
s = s.replace(OLD, NEW)
open(P, "w", encoding="utf-8", newline="\n").write(s)
print(f"ok: replaced {n} TLS blocks with Reality in {P}")
