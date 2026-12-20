"""Hardware Health Monitor & State Machine for OWRT Hub.

Evaluates device storage (MTD NAND/NOR, UBI, UBIFS, eMMC), overlay usage,
and memory across boot_id boundaries into five health statuses:
HEALTHY, WATCH, WARNING, CRITICAL, UNKNOWN (plus OFFLINE availability).
"""
import json
import time

STATUS_HEALTHY = "HEALTHY"
STATUS_WATCH = "WATCH"
STATUS_WARNING = "WARNING"
STATUS_CRITICAL = "CRITICAL"
STATUS_UNKNOWN = "UNKNOWN"
STATUS_OFFLINE = "OFFLINE"

OVERLAY_WARN_PCT = 85.0
OVERLAY_CRIT_PCT = 95.0


def init_health_db(conn):
    conn.execute(
        """
        create table if not exists hw_health_samples (
            id integer primary key autoincrement,
            router_id text not null,
            observed_at integer not null,
            boot_id text not null default '',
            status text not null,
            overlay_used_pct real,
            mem_available_kb integer,
            ubifs_errors integer,
            ubi_errors integer,
            ecc_failures_max integer,
            corrected_bits_max integer,
            bad_blocks_max integer,
            bad_peb_count integer,
            mtd_json text not null default '[]',
            ubi_json text not null default 'null',
            reason text not null default '',
            recommendation text not null default ''
        )
        """
    )
    conn.execute(
        "create index if not exists idx_hw_samples_router_time on hw_health_samples (router_id, observed_at desc, id desc)"
    )
    conn.execute(
        """
        create table if not exists hw_health_transitions (
            id integer primary key autoincrement,
            router_id text not null,
            changed_at integer not null,
            from_status text not null,
            to_status text not null,
            boot_id text not null default '',
            reason text not null default '',
            recommendation text not null default ''
        )
        """
    )
    conn.execute(
        "create index if not exists idx_hw_trans_router_time on hw_health_transitions (router_id, changed_at desc, id desc)"
    )


def _safe_int(val):
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _safe_float(val):
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _mtd_by_dev(mtd_list):
    out = {}
    for item in mtd_list or []:
        if isinstance(item, dict) and item.get("dev"):
            out[str(item["dev"])] = item
    return out


def evaluate_router_health(sample, history_samples=None, *, online=True):
    """Classify router hardware health without summing overlapping MTD partitions."""
    history = list(history_samples or [])
    if not online:
        last_status = history[0].get("status") if history else STATUS_UNKNOWN
        return {
            "status": last_status,
            "effective_status": STATUS_OFFLINE,
            "online": False,
            "reason": "device_offline_diagnostics_required",
            "recommendation": "Проверить питание, uplink и резервные каналы управления.",
            "boot_id": str((sample or {}).get("boot_id") or ""),
        }

    if not isinstance(sample, dict) or not sample:
        return {
            "status": STATUS_UNKNOWN,
            "effective_status": STATUS_UNKNOWN,
            "online": True,
            "reason": "no_telemetry_sample",
            "recommendation": "Дождаться следующего телеметрического снимка.",
            "boot_id": "",
        }

    boot_id = str(sample.get("boot_id") or "")
    mtd = sample.get("mtd") if isinstance(sample.get("mtd"), list) else []
    emmc = sample.get("emmc") if isinstance(sample.get("emmc"), list) else []
    overlay = sample.get("overlay") if isinstance(sample.get("overlay"), dict) else {}
    ubi = sample.get("ubi") if isinstance(sample.get("ubi"), dict) else None

    ov_pct = _safe_float(overlay.get("used_pct"))
    ov_ro = overlay.get("read_only")
    mem_avail = _safe_int(sample.get("mem_available_kb"))
    ubifs_err = _safe_int(sample.get("ubifs_errors"))
    ubi_err = _safe_int(sample.get("ubi_errors"))

    if not mtd and not emmc and ov_pct is None and mem_avail is None:
        return {
            "status": STATUS_UNKNOWN,
            "effective_status": STATUS_UNKNOWN,
            "online": True,
            "reason": "insufficient_metrics",
            "recommendation": "Проверить доступность /sys/class/mtd и df /overlay на устройстве.",
            "boot_id": boot_id,
        }

    # Find most recent previous sample in the same boot_id for delta comparison.
    prev_same_boot = None
    for h in history:
        if boot_id and h.get("boot_id") == boot_id:
            prev_same_boot = h
            break

    prev_mtd = _mtd_by_dev(json.loads(prev_same_boot["mtd_json"]) if prev_same_boot and isinstance(prev_same_boot.get("mtd_json"), str) else (prev_same_boot or {}).get("mtd"))
    prev_ubifs = _safe_int((prev_same_boot or {}).get("ubifs_errors"))

    reasons = []
    recs = []
    level = 0  # 0=HEALTHY, 1=WATCH, 2=WARNING, 3=CRITICAL

    def bump(new_level, reason, rec):
        nonlocal level
        if new_level > level:
            level = new_level
        reasons.append(reason)
        if rec and rec not in recs:
            recs.append(rec)

    if ov_ro is True:
        bump(3, "overlay_read_only", "Файловая система /overlay переведена в read-only; требуется бэкап и диагностика накопителя.")
    if ov_pct is not None:
        if ov_pct >= OVERLAY_CRIT_PCT:
            bump(3, f"overlay_critical:{ov_pct:.1f}%", "Освободить /overlay или перенести пакеты в SquashFS-образ.")
        elif ov_pct >= OVERLAY_WARN_PCT:
            bump(2, f"overlay_warning:{ov_pct:.1f}%", "Проверить крупные файлы и дубликаты кэшей в /overlay.")

    if ubi:
        bad_peb = _safe_int(ubi.get("bad_peb_count")) or 0
        corr_vols = _safe_int(ubi.get("corrupted_volumes")) or 0
        if bad_peb > 0 or corr_vols > 0:
            bump(3, f"ubi_bad_peb={bad_peb},corrupted={corr_vols}", "Снять полный бэкап; деградация UBI PEB.")

    if ubi_err is not None and ubi_err > 0:
        bump(2, f"ubi_dmesg_errors={ubi_err}", "Проверить dmesg на ошибки UBI и состояние резервных PEB.")

    if ubifs_err is not None and ubifs_err > 0:
        if prev_ubifs is not None and ubifs_err > prev_ubifs:
            bump(3, f"ubifs_errors_growing:{prev_ubifs}->{ubifs_err}", "Активные ошибки UBIFS; не выполнять авточистку, снять бэкап.")
        elif prev_same_boot is None and any((_safe_int(h.get("ubifs_errors")) or 0) > 0 for h in history if h.get("boot_id") != boot_id):
            bump(2, f"ubifs_errors_persisted_after_reboot:{ubifs_err}", "Ошибки UBIFS сохраняются после перезагрузки; запланировать перепрошивку/замену.")
        else:
            bump(1, f"ubifs_errors_static:{ubifs_err}", "Наблюдать счётчик UBIFS; новых ошибок в текущем boot нет.")

    corr_notes = []
    for part in mtd:
        dev = str(part.get("dev") or "mtd?")
        bad = _safe_int(part.get("bad_blocks")) or 0
        ecc = _safe_int(part.get("ecc_failures")) or 0
        corr = _safe_int(part.get("corrected_bits")) or 0
        pp = prev_mtd.get(dev) or {}
        prev_ecc = _safe_int(pp.get("ecc_failures"))
        prev_corr = _safe_int(pp.get("corrected_bits"))

        if bad > 0:
            bump(3, f"{dev}:bad_blocks={bad}", "Обнаружены bad blocks; подготовить резервную замену.")
        if ecc > 0:
            if prev_ecc is not None and ecc > prev_ecc:
                bump(3, f"{dev}:ecc_failures_growing:{prev_ecc}->{ecc}", "Рост некорректируемых ECC-ошибок.")
            else:
                bump(1, f"{dev}:ecc_failures_static={ecc}", "Стартовые/статические ECC-ошибки без роста; продолжать наблюдение.")
        if corr > 0:
            if prev_corr is not None and corr > prev_corr + 100:
                bump(2, f"{dev}:corrected_bits_growing:{prev_corr}->{corr}", "Заметный рост исправленных ECC-битов; наблюдать динамику.")
            else:
                corr_notes.append(f"{dev}:corrected_bits={corr}")

    if mem_avail is not None:
        if mem_avail < 4096:
            bump(3, f"ram_critical:{mem_avail}kB", "Критически мало свободной RAM (<4 МБ).")
        elif mem_avail < 8192:
            bump(2, f"ram_low:{mem_avail}kB", "Мало свободной RAM (<8 МБ).")

    status_map = {0: STATUS_HEALTHY, 1: STATUS_WATCH, 2: STATUS_WARNING, 3: STATUS_CRITICAL}
    status = status_map[level]
    if level == 0 and corr_notes:
        reasons.extend(corr_notes)
    reason_str = "; ".join(reasons) if reasons else "all_checks_clean"
    rec_str = " ".join(recs) if recs else "Аномалий не обнаружено."

    return {
        "status": status,
        "effective_status": status,
        "online": True,
        "reason": reason_str,
        "recommendation": rec_str,
        "boot_id": boot_id,
    }


def record_health_sample(conn, router_id, sample, observed_at=None, online=True):
    """Persist a hardware health sample and emit status transitions when changed."""
    init_health_db(conn)
    ts = int(observed_at or time.time())
    rows = conn.execute(
        "select * from hw_health_samples where router_id = ? order by observed_at desc, id desc limit 20",
        (router_id,),
    ).fetchall()
    history = [dict(r) for r in rows]
    verdict = evaluate_router_health(sample, history, online=online)

    mtd = sample.get("mtd") if isinstance(sample, dict) and isinstance(sample.get("mtd"), list) else []
    ubi = sample.get("ubi") if isinstance(sample, dict) and isinstance(sample.get("ubi"), dict) else None
    overlay = sample.get("overlay") if isinstance(sample, dict) and isinstance(sample.get("overlay"), dict) else {}

    ecc_vals = [_safe_int(p.get("ecc_failures")) for p in mtd if _safe_int(p.get("ecc_failures")) is not None]
    corr_vals = [_safe_int(p.get("corrected_bits")) for p in mtd if _safe_int(p.get("corrected_bits")) is not None]
    bad_vals = [_safe_int(p.get("bad_blocks")) for p in mtd if _safe_int(p.get("bad_blocks")) is not None]

    conn.execute(
        """
        insert into hw_health_samples (
            router_id, observed_at, boot_id, status, overlay_used_pct, mem_available_kb,
            ubifs_errors, ubi_errors, ecc_failures_max, corrected_bits_max, bad_blocks_max,
            bad_peb_count, mtd_json, ubi_json, reason, recommendation
        ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            router_id,
            ts,
            verdict["boot_id"],
            verdict["status"],
            _safe_float(overlay.get("used_pct")),
            _safe_int((sample or {}).get("mem_available_kb")),
            _safe_int((sample or {}).get("ubifs_errors")),
            _safe_int((sample or {}).get("ubi_errors")),
            max(ecc_vals) if ecc_vals else None,
            max(corr_vals) if corr_vals else None,
            max(bad_vals) if bad_vals else None,
            _safe_int((ubi or {}).get("bad_peb_count")),
            json.dumps(mtd, separators=(",", ":")),
            json.dumps(ubi, separators=(",", ":")),
            verdict["reason"],
            verdict["recommendation"],
        ),
    )

    prev_status = history[0]["status"] if history else None
    if prev_status and prev_status != verdict["status"]:
        conn.execute(
            """
            insert into hw_health_transitions (
                router_id, changed_at, from_status, to_status, boot_id, reason, recommendation
            ) values (?, ?, ?, ?, ?, ?, ?)
            """,
            (router_id, ts, prev_status, verdict["status"], verdict["boot_id"], verdict["reason"], verdict["recommendation"]),
        )
    return verdict


def get_health_overview(conn):
    init_health_db(conn)
    rows = conn.execute(
        """
        select s.* from hw_health_samples s
        inner join (
            select router_id, max(id) as max_id from hw_health_samples group by router_id
        ) latest on s.id = latest.max_id
        order by s.router_id asc
        """
    ).fetchall()
    return [dict(r) for r in rows]


def get_router_health_history(conn, router_id, limit=100):
    init_health_db(conn)
    samples = conn.execute(
        "select * from hw_health_samples where router_id = ? order by observed_at desc, id desc limit ?",
        (router_id, max(1, min(int(limit), 1000))),
    ).fetchall()
    transitions = conn.execute(
        "select * from hw_health_transitions where router_id = ? order by changed_at desc, id desc limit 100",
        (router_id,),
    ).fetchall()
    return {
        "router_id": router_id,
        "samples": [dict(r) for r in samples],
        "transitions": [dict(r) for r in transitions],
    }
