#!/usr/bin/env python3
"""Optional OpenWrt ImageBuilder command & manifest helper for OWRT Hub.

Allows users to build custom SquashFS firmware with their chosen packages,
explicitly opting in/out of optional components such as Tailscale or Podkop.
"""
import hashlib
import json
from pathlib import Path
import re


def load_profiles(path=None):
    p = Path(path) if path else (Path(__file__).resolve().parent / "profiles.example.json")
    return json.loads(p.read_text(encoding="utf-8"))


def resolve_packages(
    base_packages,
    *,
    profile_extra=None,
    include_packages=None,
    exclude_packages=None,
    include_tailscale=False,
    include_podkop=False,
):
    pkgs = list(base_packages or [])
    for p in profile_extra or []:
        if p not in pkgs:
            pkgs.append(p)
    if include_tailscale and "tailscale" not in pkgs:
        pkgs.append("tailscale")
    if include_podkop:
        for p in ("kmod-nft-tproxy", "podkop", "luci-app-podkop", "podkop-engine"):
            if p not in pkgs:
                pkgs.append(p)
    for p in include_packages or []:
        if p not in pkgs:
            pkgs.append(p)
    excluded = set(exclude_packages or ())
    return [p for p in pkgs if p not in excluded and p.lstrip("-") not in excluded]


def build_make_args(
    profile_id,
    *,
    profiles_data=None,
    include_packages=None,
    exclude_packages=None,
    include_tailscale=False,
    include_podkop=False,
    files_dir=None,
):
    data = profiles_data or load_profiles()
    profile = data["profiles"][profile_id]
    packages = resolve_packages(
        data.get("base_packages", []),
        profile_extra=profile.get("extra_packages"),
        include_packages=include_packages,
        exclude_packages=exclude_packages,
        include_tailscale=include_tailscale,
        include_podkop=include_podkop,
    )
    args = ["make", "image", f"PROFILE={profile['ib_profile']}", f"PACKAGES={' '.join(packages)}"]
    if files_dir:
        args.append(f"FILES={files_dir}")
    return args


def verify_sha256sums(image_path, sums_path):
    img = Path(image_path)
    sums = Path(sums_path).read_text(encoding="utf-8")
    pattern = re.compile(rf"^([0-9a-fA-F]{{64}})\s+\*?{re.escape(img.name)}$", re.M)
    m = pattern.search(sums)
    if not m:
        raise ValueError(f"Checksum entry not found for {img.name}")
    expected = m.group(1).lower()
    actual = hashlib.sha256(img.read_bytes()).hexdigest().lower()
    if actual != expected:
        raise ValueError(f"SHA-256 mismatch for {img.name}: {actual} != {expected}")
    return actual
