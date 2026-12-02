#!/usr/bin/env python3
"""Suppress the false "update available" badge on a PATCHED hub deployment.

The panel decides there is an update by comparing the sha256 of the candidate it
fetches (from the pinned RAW_REPO_BASE commit) against HUB_LOADED_REVISION, which
is the sha256 of the RUNNING file. Because this deployment is patched (Reality +
hardening), the running file's sha differs from the unpatched upstream even though
both are the same pinned commit -> the panel always reports "available".

Fix: record the sha256 of the UNPATCHED upstream hub.py at the pinned commit as
HUB_UPSTREAM_BASE_REVISION and compare the fetched candidate against THAT instead
of against the patched running file. Since the pin never moves, the panel now
correctly reports "current". If the pin is ever changed to a newer commit, the
mismatch reappears and the update indicator becomes meaningful again.

Exact-string replacement with a self-verifying match count (same pattern as
apply-hardening.py / apply-reality.py): any drift aborts without writing.

Usage: apply-update-suppress.py /opt/owrt-remote/owrt-remote-hub.py
"""
import sys

# Verified 2026-11-28: sha256 of
# https://raw.githubusercontent.com/kzolotarev95/luci-app-owrt-remote/a11ebe4f8a4a2fcf247852fa3a44ed64ecdc310e/vps/owrt-remote-hub.py
BASE_SHA = "fe7ffc0f4b5903fff07e393b0ff752ff9b2b9ca1ce13557954be37c3124e0f87"

CONST_OLD = "HUB_LOADED_REVISION, HUB_LOADED_VERSION, HUB_LOADED_RELEASE = _hub_source_identity()\n"
CONST_NEW = (
    "HUB_LOADED_REVISION, HUB_LOADED_VERSION, HUB_LOADED_RELEASE = _hub_source_identity()\n"
    "# sha256 of the UNPATCHED upstream hub.py at the pinned commit a11ebe4f. The\n"
    "# panel compares the fetched candidate against this base instead of against\n"
    "# HUB_LOADED_REVISION (which differs because this deployment is patched:\n"
    "# Reality + hardening). This suppresses the false \"update available\" badge.\n"
    'HUB_UPSTREAM_BASE_REVISION = "' + BASE_SHA + '"\n'
)

AVAILABLE_OLD = (
    "                    'available': bool(self.remote_revision and (self.remote_revision != revision or retry_available)\n"
    "                                      and not source_older and not self.source_incompatible),\n"
)
AVAILABLE_NEW = (
    "                    'available': bool(self.remote_revision and (self.remote_revision != HUB_UPSTREAM_BASE_REVISION or retry_available)\n"
    "                                      and not source_older and not self.source_incompatible),\n"
)


def main(path):
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()

    if "HUB_UPSTREAM_BASE_REVISION" in text:
        print(f"ABORT {path}: already patched (HUB_UPSTREAM_BASE_REVISION present)", file=sys.stderr)
        sys.exit(1)

    n_const = text.count(CONST_OLD)
    if n_const != 1:
        print(f"ABORT {path}: expected 1 occurrence of the identity-assignment line, found {n_const}", file=sys.stderr)
        sys.exit(1)

    n_avail = text.count(AVAILABLE_OLD)
    if n_avail != 1:
        print(f"ABORT {path}: expected 1 occurrence of the 'available' comparison, found {n_avail}", file=sys.stderr)
        sys.exit(1)

    text = text.replace(CONST_OLD, CONST_NEW, 1)
    text = text.replace(AVAILABLE_OLD, AVAILABLE_NEW, 1)

    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"OK {path}: false update badge suppressed (base {BASE_SHA[:12]}…)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: apply-update-suppress.py FILE", file=sys.stderr)
        sys.exit(2)
    main(sys.argv[1])
