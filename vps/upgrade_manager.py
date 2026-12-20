"""Universal Firmware & Fleet Upgrade Manager for OWRT Hub.

Supports official OpenWrt images, user-supplied images, and optional custom
SquashFS builds without tying to any specific vendor/fleet infrastructure.
Sending sysupgrade never marks an upgrade as successful until postcheck verifies
the new boot_id and target release.
"""
import json
import time

JOB_PREFLIGHT = "PREFLIGHT"
JOB_STAGED = "STAGED"
JOB_FLASHING = "FLASHING"
JOB_AWAITING_POSTCHECK = "AWAITING_POSTCHECK"
JOB_VERIFIED = "VERIFIED"
JOB_OFFLINE_TIMEOUT = "OFFLINE_TIMEOUT"
JOB_FAILED = "FAILED"

MIN_RAM_KB = 24 * 1024


def init_upgrade_db(conn):
    conn.execute(
        """
        create table if not exists upgrade_jobs (
            id integer primary key autoincrement,
            router_id text not null,
            source_kind text not null default 'official',
            target_version text not null default '',
            image_board text not null default '',
            image_sha256 text not null default '',
            state text not null,
            pre_boot_id text not null default '',
            post_boot_id text not null default '',
            uplink_kind text not null default 'wired_wan',
            mesh_role text not null default '',
            preflight_json text not null default '{}',
            error text not null default '',
            created_at integer not null,
            updated_at integer not null
        )
        """
    )
    conn.execute(
        "create index if not exists idx_upgrade_jobs_router on upgrade_jobs (router_id, updated_at desc, id desc)"
    )


def evaluate_upgrade_preflight(router_info, image_info, *, backup_status=None, alt_channels=None, mesh_pending_leaves=0):
    """Fail-closed preflight before staging or flashing firmware."""
    reasons = []
    warnings = []

    r_board = str((router_info or {}).get("board_name") or "").strip()
    i_board = str((image_info or {}).get("board_name") or "").strip()
    if not r_board or not i_board or r_board != i_board:
        reasons.append(f"board_mismatch:router={r_board or 'unknown'},image={i_board or 'unknown'}")

    if not (router_info or {}).get("sysupgrade_available", True):
        reasons.append("sysupgrade_missing")

    ram_kb = (router_info or {}).get("mem_available_kb")
    if ram_kb is not None and int(ram_kb) < MIN_RAM_KB:
        warnings.append(f"low_ram_kb:{ram_kb}")

    if not backup_status or not backup_status.get("tar_ok"):
        reasons.append("verified_readable_backup_required")

    channels = list(alt_channels or [])
    if (router_info or {}).get("require_backup_channel", True) and len(channels) == 0:
        reasons.append("no_backup_management_channel")

    uplink = str((router_info or {}).get("uplink_kind") or "wired_wan")
    mesh_role = str((router_info or {}).get("mesh_role") or "")
    if uplink == "wireless_mesh_backhaul" and mesh_role == "gw" and int(mesh_pending_leaves or 0) > 0:
        reasons.append(f"mesh_gateway_order_violation:pending_leaves={mesh_pending_leaves}")

    return {
        "ok": len(reasons) == 0,
        "reasons": reasons,
        "warnings": warnings,
        "uplink_kind": uplink,
    }


def create_upgrade_job(conn, router_id, *, source_kind="official", target_version="", image_board="", image_sha256="", pre_boot_id="", uplink_kind="wired_wan", mesh_role="", preflight_result=None, now_ts=None):
    init_upgrade_db(conn)
    ts = int(now_ts or time.time())
    pf = preflight_result or {"ok": True}
    state = JOB_PREFLIGHT if pf.get("ok") else JOB_FAILED
    err = "" if pf.get("ok") else ";".join(pf.get("reasons") or ["preflight_failed"])
    cur = conn.execute(
        """
        insert into upgrade_jobs (
            router_id, source_kind, target_version, image_board, image_sha256,
            state, pre_boot_id, uplink_kind, mesh_role, preflight_json, error,
            created_at, updated_at
        ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            router_id,
            source_kind,
            target_version,
            image_board,
            image_sha256,
            state,
            pre_boot_id,
            uplink_kind,
            mesh_role,
            json.dumps(pf, separators=(",", ":")),
            err,
            ts,
            ts,
        ),
    )
    return {"job_id": cur.lastrowid, "state": state, "error": err}


def mark_sysupgrade_dispatched(conn, job_id, *, now_ts=None):
    """Sending sysupgrade transitions to AWAITING_POSTCHECK, never VERIFIED."""
    ts = int(now_ts or time.time())
    conn.execute(
        "update upgrade_jobs set state = ?, updated_at = ? where id = ?",
        (JOB_AWAITING_POSTCHECK, ts, job_id),
    )
    return JOB_AWAITING_POSTCHECK


def evaluate_postcheck(conn, job_id, *, online=True, current_boot_id="", current_version="", wait_elapsed_s=0, max_wait_s=300, now_ts=None):
    ts = int(now_ts or time.time())
    row = conn.execute("select * from upgrade_jobs where id = ?", (job_id,)).fetchone()
    if not row:
        raise ValueError("upgrade job not found")
    job = dict(row)

    if not online:
        if int(wait_elapsed_s) >= int(max_wait_s):
            conn.execute(
                "update upgrade_jobs set state = ?, error = ?, updated_at = ? where id = ?",
                (JOB_OFFLINE_TIMEOUT, "device_did_not_return_after_sysupgrade", ts, job_id),
            )
            return JOB_OFFLINE_TIMEOUT
        return JOB_AWAITING_POSTCHECK

    if current_boot_id and current_boot_id != job["pre_boot_id"] and (
        not job["target_version"] or current_version == job["target_version"]
    ):
        conn.execute(
            "update upgrade_jobs set state = ?, post_boot_id = ?, updated_at = ? where id = ?",
            (JOB_VERIFIED, current_boot_id, ts, job_id),
        )
        return JOB_VERIFIED

    conn.execute(
        "update upgrade_jobs set state = ?, error = ?, updated_at = ? where id = ?",
        (JOB_FAILED, "postcheck_version_or_boot_mismatch", ts, job_id),
    )
    return JOB_FAILED


def list_upgrade_jobs(conn, router_id=None, limit=50):
    init_upgrade_db(conn)
    if router_id:
        rows = conn.execute(
            "select * from upgrade_jobs where router_id = ? order by updated_at desc, id desc limit ?",
            (router_id, max(1, min(int(limit), 200))),
        ).fetchall()
    else:
        rows = conn.execute(
            "select * from upgrade_jobs order by updated_at desc, id desc limit ?",
            (max(1, min(int(limit), 200)),),
        ).fetchall()
    return [dict(r) for r in rows]
