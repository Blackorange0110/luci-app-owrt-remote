# Upstream developer report — luci-app-owrt-remote

The deployment is built on the pinned commit
`a11ebe4f8a4a2fcf247852fa3a44ed64ecdc310e` (installed strictly from it, not from
`main`), with several local patches on top. Below is what was changed and why,
without any addresses or keys.

## Changes on top of the commit

**1. Reverse-tunnel transport switched to VLESS+Reality (selfSNI).**
Out of the box the app carries the reverse tunnel as VLESS with no transport
encryption; our environment can shape that. The patch changes:

- inbound (`make_server_xray_config`) → `security:reality`: `dest` pointing at a
  local camouflage server, `serverNames`, `privateKey`, `shortIds`, `show:false`,
  listen `127.0.0.1`;
- both router outbounds → `security:reality`: `serverName=vps_host`, `publicKey`,
  `shortId`, `fingerprint: firefox`, `spiderX: "/"`;
- on the agent side (`render_client_config`) — the same outbounds in Reality.

**2. Camouflage site as the fallback.** A non-Reality probe (curl/DPI) against the
Reality port gets an ordinary status page: `index.html`, `favicon`, `sitemap.xml`,
`robots.txt`, `404`, `history`. An SNI multiplexer on 443 routes panel / Reality /
fallback by server name.

**3. Removed the permanent admin backdoor.** `legacy_admin_ok()` compared a cookie
against the static `hub-session.token` and granted admin rights with no session and
no TTL. The patch makes it `return False`; login now requires a real session from
`hub-sessions.json` (TTL-bound). The static token was rotated afterwards.

**4. Systemd hardening for the Hub unit.** `NoNewPrivileges`, `ProtectHome`,
`ProtectKernelTunables`, `ProtectControlGroups`.

**5. Suppressed the false "update available" badge.** The updater compares the
sha256 of the downloaded candidate against the sha256 of the *running* file. Because
the file is patched locally, the hashes always differ — the panel permanently shows
"update available" even though the commit is the same. Fix: a
`HUB_UPSTREAM_BASE_REVISION` constant (sha256 of the unpatched file at the pinned
commit) is added, and the candidate is compared against it instead of against the
running file's hash.

## Suggestions for upstream

1. **Updater and local patches.** Comparing "running file sha vs candidate sha"
   breaks under any local modification. It is more robust to compare
   `version + HUB_PACKAGE_RELEASE` (both are already computed), or to introduce an
   explicit "upstream base revision" field/file the deployment is built from. This
   removes false "update available" reports without fork-side workarounds.

2. **`legacy_admin_ok` / static `hub-session.token`.** A permanent admin via a cookie
   equal to the static token, with no session and no TTL, is a backdoor. Recommend
   removing it from upstream (keep only TTL-bound sessions) and, if needed,
   documenting token rotation explicitly.

3. **Reality/selfSNI as a first-class option.** Unencrypted (or TLS) transport gets
   DPI-shaped in some networks. Making `security` (none / tls / reality) configurable
   via environment or an `add-router` flag would avoid maintaining a fork patch on
   `make_server_xray_config` / `render_client_config`.

4. **Minor:** `MIN_PASSWORD_LENGTH=4` is too low for an admin panel; raise it and
   force a password change on first login.

All patches are idempotent (exact string + match count, abort on drift), stored as
separate `apply-*.py` scripts, and re-applied after every Hub update. No
addresses/domains/keys are committed to the repository.
