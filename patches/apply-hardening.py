#!/usr/bin/env python3
"""Apply the auth-backdoor hardening patch to owrt-remote-hub.py.

Closes the "static hub-session.token == permanent admin" hole: a cookie equal
to the static token previously passed legacy_admin_ok() and therefore
admin_ok(), granting admin/owner rights with no session and no TTL. After this
patch the only way in is a real password/passkey session tracked in
hub-sessions.json with SESSION_TTL.

Exact-string replacement with a self-verifying match count (same pattern as
apply-tls.py): any drift aborts without writing.
"""
import sys

OLD = (
    "    def legacy_admin_ok(self):\n"
    "        return secrets.compare_digest(self.current_session_token(), self.app.session_token)\n"
    "\n"
    "    def admin_ok(self):\n"
    "        return bool(self.current_hub_session()) or self.legacy_admin_ok()\n"
)

NEW = (
    "    def legacy_admin_ok(self):\n"
    "        # Hardened 2026-11-28: the static hub-session.token must never\n"
    "        # grant a permanent admin session. Only real sessions (TTL-bound)\n"
    "        # in hub-sessions.json authenticate admin/owner actions now.\n"
    "        return False\n"
    "\n"
    "    def admin_ok(self):\n"
    "        return bool(self.current_hub_session())\n"
)


def main(path):
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    found = text.count(OLD)
    if found != 1:
        print(f"ABORT {path}: expected 1 occurrence of the legacy_admin_ok/admin_ok block, found {found}", file=sys.stderr)
        sys.exit(1)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace(OLD, NEW))
    print(f"OK {path}: legacy admin backdoor removed")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: apply-hardening.py FILE", file=sys.stderr)
        sys.exit(2)
    main(sys.argv[1])
