"""Backup Manager for OWRT Hub.

Tracks backup coverage, freshness, SHA-256 integrity, and real tar.gz readability
(catching truncated archives even when SHA-256 matches, e.g. the mesh-3 case).
Never stores archive contents or secrets in SQLite.
"""
import hashlib
from pathlib import Path
import tarfile
import time

STATUS_OK = "OK"
STATUS_UNREADABLE = "UNREADABLE"
STATUS_SHA_MISMATCH = "SHA_MISMATCH"
STATUS_STALE = "STALE"
STATUS_MISSING = "MISSING"

DEFAULT_FRESHNESS_MAX_AGE_S = 7 * 86400


def init_backup_db(conn):
    conn.execute(
        """
        create table if not exists backup_artifacts (
            id integer primary key autoincrement,
            router_id text not null,
            kind text not null default 'config',
            label text not null default '',
            file_path text not null default '',
            size_bytes integer not null default 0,
            sha256 text not null default '',
            created_at integer not null,
            sha_ok integer not null default 0,
            tar_ok integer not null default 0,
            file_count integer not null default 0,
            status text not null default 'UNKNOWN'
        )
        """
    )
    conn.execute(
        "create index if not exists idx_backup_artifacts_router_time on backup_artifacts (router_id, created_at desc, id desc)"
    )
    conn.execute(
        """
        create table if not exists backup_checks (
            id integer primary key autoincrement,
            artifact_id integer not null,
            checked_at integer not null,
            check_kind text not null,
            result text not null,
            details text not null default ''
        )
        """
    )


def compute_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_backup_archive(file_path, expected_sha256=None):
    """Verify both SHA-256 and full tar.gz stream readability."""
    p = Path(file_path)
    if not p.is_file():
        return {
            "exists": False,
            "sha_ok": False,
            "tar_ok": False,
            "size_bytes": 0,
            "sha256": "",
            "file_count": 0,
            "status": STATUS_MISSING,
            "details": "file_not_found",
        }

    size_bytes = p.stat().st_size
    actual_sha = compute_sha256(p)
    sha_ok = True if not expected_sha256 else (actual_sha.lower() == str(expected_sha256).strip().lower())

    tar_ok = False
    file_count = 0
    details = "ok"
    try:
        with tarfile.open(p, "r:gz") as tf:
            members = tf.getmembers()
            # Ensure the gzip stream is read through to EOF, not just header.
            for m in members:
                if m.isfile():
                    f = tf.extractfile(m)
                    if f is not None:
                        while f.read(32768):
                            pass
            file_count = len(members)
            tar_ok = file_count > 0
            if not tar_ok:
                details = "empty_archive"
    except Exception as exc:
        tar_ok = False
        details = f"tar_error:{type(exc).__name__}"

    if not sha_ok:
        status = STATUS_SHA_MISMATCH
        details = "sha256_mismatch"
    elif not tar_ok:
        status = STATUS_UNREADABLE
    else:
        status = STATUS_OK

    return {
        "exists": True,
        "sha_ok": sha_ok,
        "tar_ok": tar_ok,
        "size_bytes": size_bytes,
        "sha256": actual_sha,
        "file_count": file_count,
        "status": status,
        "details": details,
    }


def register_backup_artifact(conn, router_id, file_path, *, kind="config", label="", expected_sha256=None, created_at=None, keep_last=5):
    init_backup_db(conn)
    ts = int(created_at or time.time())
    ver = verify_backup_archive(file_path, expected_sha256=expected_sha256)
    cur = conn.execute(
        """
        insert into backup_artifacts (
            router_id, kind, label, file_path, size_bytes, sha256,
            created_at, sha_ok, tar_ok, file_count, status
        ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            router_id,
            kind,
            label,
            str(file_path),
            ver["size_bytes"],
            ver["sha256"],
            ts,
            1 if ver["sha_ok"] else 0,
            1 if ver["tar_ok"] else 0,
            ver["file_count"],
            ver["status"],
        ),
    )
    artifact_id = cur.lastrowid
    conn.execute(
        "insert into backup_checks (artifact_id, checked_at, check_kind, result, details) values (?, ?, ?, ?, ?)",
        (artifact_id, ts, "sha256+tar_tz", ver["status"], ver["details"]),
    )
    if ver["status"] == STATUS_OK and keep_last and int(keep_last) > 0:
        prune_router_backups(conn, router_id, keep_last=int(keep_last))
    return {"artifact_id": artifact_id, **ver}


def prune_router_backups(conn, router_id, keep_last=5):
    """Keep the newest `keep_last` OK backups plus the first `auto_initial` baseline."""
    init_backup_db(conn)
    keep_last = max(1, int(keep_last))
    rows = conn.execute(
        "select id, kind, status, file_path from backup_artifacts where router_id = ? order by created_at desc, id desc",
        (router_id,),
    ).fetchall()
    ok_rows = [r for r in rows if r["status"] == STATUS_OK]
    if len(ok_rows) <= keep_last:
        return 0
    keep_ids = {r["id"] for r in ok_rows[:keep_last]}
    initial = next((r for r in reversed(ok_rows) if r["kind"] == "auto_initial"), None)
    if initial:
        keep_ids.add(initial["id"])
    removed = 0
    for r in rows:
        if r["id"] in keep_ids:
            continue
        if r["status"] != STATUS_OK and r["id"] == rows[0]["id"]:
            continue
        fpath = Path(str(r["file_path"] or ""))
        try:
            fpath.unlink(missing_ok=True)
        except OSError:
            pass
        conn.execute("delete from backup_checks where artifact_id = ?", (r["id"],))
        conn.execute("delete from backup_artifacts where id = ?", (r["id"],))
        removed += 1
    return removed


def get_router_backups(conn, router_id, limit=50):
    init_backup_db(conn)
    rows = conn.execute(
        "select * from backup_artifacts where router_id = ? order by created_at desc, id desc limit ?",
        (router_id, max(1, min(int(limit), 500))),
    ).fetchall()
    return [dict(r) for r in rows]


def get_backup_coverage(conn, router_ids, *, now_ts=None, max_age_s=DEFAULT_FRESHNESS_MAX_AGE_S):
    init_backup_db(conn)
    now = int(now_ts or time.time())
    items = []
    for rid in router_ids:
        latest = conn.execute(
            "select * from backup_artifacts where router_id = ? order by created_at desc, id desc limit 1",
            (rid,),
        ).fetchone()
        if not latest:
            items.append({"router_id": rid, "status": STATUS_MISSING, "latest": None, "age_s": None})
            continue
        row = dict(latest)
        age_s = max(0, now - int(row["created_at"]))
        status = row["status"]
        if status == STATUS_OK and age_s > max_age_s:
            status = STATUS_STALE
        items.append({"router_id": rid, "status": status, "latest": row, "age_s": age_s})
    return items


def check_or_decide_auto_backup(conn, router_id, *, now_ts=None, verify_interval_s=86400, max_age_s=DEFAULT_FRESHNESS_MAX_AGE_S):
    """Return 'auto_initial', 'auto_periodic', or None if a valid fresh backup already exists."""
    init_backup_db(conn)
    now = int(now_ts if now_ts is not None else time.time())
    items = get_router_backups(conn, router_id, limit=1)
    if not items:
        return "auto_initial"
    latest = items[0]
    age = now - int(latest.get("created_at") or 0)
    fpath = Path(str(latest.get("file_path") or ""))
    if not fpath.is_file() or latest.get("status") != STATUS_OK or age >= int(max_age_s):
        return "auto_periodic"
    chk_row = conn.execute(
        "select max(checked_at) from backup_checks where artifact_id = ?",
        (latest["id"],),
    ).fetchone()
    last_verified = int((chk_row[0] if chk_row and chk_row[0] else 0) or latest.get("created_at") or 0)
    if now - last_verified >= int(verify_interval_s):
        ver = verify_backup_archive(fpath, expected_sha256=latest.get("sha256"))
        if ver.get("status") != STATUS_OK:
            return "auto_periodic"
        conn.execute(
            "insert into backup_checks (artifact_id, checked_at, check_kind, result, details) values (?, ?, ?, ?, ?)",
            (latest["id"], now, "periodic_verify", ver["status"], ver.get("details") or "ok"),
        )
    return None
