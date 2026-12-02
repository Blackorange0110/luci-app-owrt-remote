#!/usr/bin/env python3
"""Apply the TLS-on-reverse patch to OWRT Hub's Xray config generators.

This closes the "VLESS reverse runs with security:none" gap: the reverse leg
between the VPS and the router is switched from transport security "none" to
"tls", using a Let's Encrypt certificate that covers both hub.example.com
(panel) and owrt.example.com (reverse SNI).

Targets:
  --hub FILE    patch vps/owrt-remote-hub.py (server inbound + router outbounds)
  --agent FILE  patch files/usr/sbin/owrt-remote (client outbounds)

Every replacement is exact-string based and self-verifies the expected number
of matches; on any mismatch the script aborts without writing anything, so a
drift from upstream fails loudly instead of corrupting the file.

Run against a copy first to review the result:
  cp file file.bak && python3 apply-tls.py --hub file && diff -u file.bak file
"""
import sys

CERT_FULLCHAIN = "/etc/letsencrypt/live/hub.example.com/fullchain.pem"
CERT_PRIVKEY = "/etc/letsencrypt/live/hub.example.com/privkey.pem"


def apply(path, replacements):
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    for old, new, expect in replacements:
        found = text.count(old)
        if found != expect:
            print(
                f"ABORT {path}: expected {expect} occurrence(s) of a block, found {found}",
                file=sys.stderr,
            )
            print("block head:", repr(old[:80]), file=sys.stderr)
            sys.exit(1)
        text = text.replace(old, new)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"OK {path}: {len(replacements)} patch group(s) applied")


def patch_hub(path):
    # Server side: the VLESS inbound that listens for router reverse dial-ins.
    server_old = (
        '            "streamSettings": {\n'
        '                "network": "tcp",\n'
        '                "security": "none",\n'
        '            },\n'
    )
    server_new = (
        '            "streamSettings": {\n'
        '                "network": "tcp",\n'
        '                "security": "tls",\n'
        '                "tlsSettings": {\n'
        '                    "certificates": [\n'
        '                        {\n'
        f'                            "certificateFile": "{CERT_FULLCHAIN}",\n'
        f'                            "keyFile": "{CERT_PRIVKEY}",\n'
        '                        },\n'
        '                    ],\n'
        '                },\n'
        '            },\n'
    )
    # Client side (Hub-generated router config): two VLESS outbounds.
    out_old = '                "streamSettings": {"network": "tcp", "security": "none"},'
    out_new = (
        '                "streamSettings": {"network": "tcp", "security": "tls", '
        '"tlsSettings": {"serverName": row["vps_host"], "allowInsecure": False}},'
    )
    apply(
        path,
        [
            (server_old, server_new, 1),
            (out_old, out_new, 2),
        ],
    )


def patch_agent(path):
    # Client side (local agent renderer): two VLESS outbounds. Uses $vps_host as
    # the TLS serverName; valid while wan_direct=0 (vps_host stays a domain).
    old = (
        '      "streamSettings": {\n'
        '        "network": "tcp",\n'
        '        "security": "none"$wan_sockopt\n'
        '      }\n'
    )
    new = (
        '      "streamSettings": {\n'
        '        "network": "tcp",\n'
        '        "security": "tls",\n'
        '        "tlsSettings": {\n'
        '          "serverName": "$(json_escape "$vps_host")",\n'
        '          "allowInsecure": false\n'
        '        }$wan_sockopt\n'
        '      }\n'
    )
    apply(path, [(old, new, 2)])


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("--hub", "--agent"):
        print("usage: apply-tls.py --hub|--agent FILE", file=sys.stderr)
        sys.exit(2)
    (patch_hub if sys.argv[1] == "--hub" else patch_agent)(sys.argv[2])
