"""MAC Integrity & Mesh Topology analyzer for OWRT Hub."""
import re

ZERO_OR_BCAST = {"00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"}
PLACEHOLDER_PREFIXES = ("02:11:22:33:44:", "02:00:11:22:33:", "00:aa:bb:cc:dd:")


def normalize_mac(mac):
    clean = str(mac or "").strip().lower()
    if re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", clean):
        return clean
    return ""


def is_locally_administered(mac):
    clean = normalize_mac(mac)
    if not clean:
        return False
    first_octet = int(clean[:2], 16)
    return bool(first_octet & 0x02)


def detect_mac_duplicates(observations, *, known_groups=None):
    """Group runtime MAC observations and classify L2/cross-segment/known conflicts.

    Each observation dict: {router_id, ifname, role, mac, addr_assign_type, segment}.
    """
    known = set(str(x).lower() for x in (known_groups or ()))
    buckets = {}
    for obs in observations or []:
        mac = normalize_mac(obs.get("mac"))
        if not mac or mac in ZERO_OR_BCAST:
            continue
        if obs.get("addr_assign_type") == 1:  # random
            continue
        if any(mac.startswith(p) for p in PLACEHOLDER_PREFIXES):
            continue
        if is_locally_administered(mac):
            continue
        rid = str(obs.get("router_id") or "").strip()
        if not rid:
            continue
        seg = str(obs.get("segment") or "default").strip()
        buckets.setdefault(mac, []).append({
            "router_id": rid,
            "ifname": str(obs.get("ifname") or ""),
            "role": str(obs.get("role") or ""),
            "segment": seg,
        })

    groups = []
    for mac, items in sorted(buckets.items()):
        routers = sorted({it["router_id"] for it in items})
        if len(routers) < 2:
            continue
        segments = sorted({it["segment"] for it in items})
        same_segment = len(segments) == 1
        if mac in known:
            severity = "KNOWN"
        elif same_segment:
            severity = "CRITICAL"
        else:
            severity = "WARNING"
        groups.append({
            "mac": mac,
            "routers": routers,
            "segments": segments,
            "same_segment": same_segment,
            "severity": severity,
            "occurrences": items,
        })
    return groups
