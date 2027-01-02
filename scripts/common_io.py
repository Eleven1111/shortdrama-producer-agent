"""Shared pure-stdlib I/O helpers and cached Swift Vision runner."""
from __future__ import annotations

import functools
import hashlib
import os
import pathlib
import platform
import shutil
import subprocess
import tempfile


def sha256_file(path: pathlib.Path) -> str:
    """Return lowercase SHA-256 hex digest of a file using 1 MiB chunks."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_path(raw: str | None, base_dir: pathlib.Path) -> pathlib.Path | None:
    """Resolve raw path relative to base_dir unless already absolute."""
    if not raw:
        return None
    p = pathlib.Path(raw)
    return p if p.is_absolute() else (base_dir / p)


def extract_asset_entries(manifest: dict) -> list[tuple[str, str, str, bool]]:
    """Return (asset_id, kind, relative_path, allow_cross_version) for flat and nested manifest.assets."""
    assets = manifest.get("assets") or {}
    items: list[tuple[str, str, str, bool]] = []
    if not isinstance(assets, dict):
        return items
    group_map = {"characters": "char", "props": "prop", "locations": "loc"}
    for key, val in assets.items():
        if key in group_map and isinstance(val, dict):
            kind = group_map[key]
            for eid, entry in val.items():
                if isinstance(entry, str) and entry.strip():
                    items.append((str(eid), kind, entry.strip(), False))
                elif isinstance(entry, dict) and isinstance(entry.get("path"), str) and entry["path"].strip():
                    items.append((str(eid), kind, entry["path"].strip(), bool(entry.get("allow_cross_version"))))
        elif isinstance(val, dict) and isinstance(val.get("path"), str) and val["path"].strip():
            raw_kind = str(val.get("kind") or "ent").lower()
            kind = {"character": "char", "char": "char", "prop": "prop", "location": "loc", "loc": "loc"}.get(raw_kind, "ent")
            items.append((str(key), kind, val["path"].strip(), bool(val.get("allow_cross_version"))))
        elif key == "hero" and isinstance(val, str) and val.strip():
            items.append(("hero", "hero", val.strip(), False))
    return items


def extract_assets_flat(manifest: dict) -> list[tuple[str, str, str]]:
    """Return list of (asset_id, kind, relative_path) supporting both flat and nested manifest.assets."""
    return [(aid, kind, rel) for aid, kind, rel, _ in extract_asset_entries(manifest)]


@functools.lru_cache(maxsize=4)
def _swiftc_tag(swiftc: str) -> str:
    """Return a short hash tag capturing OS, arch, swiftc path, and version."""
    try:
        proc = subprocess.run(
            [swiftc, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        version_text = (proc.stdout or proc.stderr or "").strip()
    except (OSError, subprocess.SubprocessError):
        version_text = ""
    raw = f"{platform.system()}|{platform.machine()}|{swiftc}|{version_text}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]


def compile_swift_tool(swift_src: pathlib.Path) -> list[str]:
    """Compile a Swift source file once into a temp cache dir, or fall back to `swift`."""
    swiftc = shutil.which("swiftc")
    if swiftc:
        sha12 = sha256_file(swift_src)[:12]
        tc_tag = _swiftc_tag(swiftc)
        uid = os.getuid() if hasattr(os, "getuid") else 0
        cache_dir = pathlib.Path(tempfile.gettempdir()) / f"shortdrama_producer_swift_cache_{uid}"
        bin_path = cache_dir / f"{swift_src.stem}_{sha12}_{tc_tag}"
        if bin_path.is_file() and os.access(bin_path, os.X_OK):
            return [str(bin_path)]
        tmp_bin: pathlib.Path | None = None
        try:
            cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(cache_dir, 0o700)
            fd, tmp_name = tempfile.mkstemp(prefix=f"{swift_src.stem}_{sha12}_{tc_tag}_", dir=cache_dir)
            os.close(fd)
            tmp_bin = pathlib.Path(tmp_name)
            subprocess.run(
                [swiftc, "-O", str(swift_src), "-o", str(tmp_bin)],
                capture_output=True,
                check=True,
            )
            if tmp_bin.is_file() and not os.access(tmp_bin, os.X_OK):
                os.chmod(tmp_bin, tmp_bin.stat().st_mode | 0o111)
            os.replace(tmp_bin, bin_path)
            tmp_bin = None
            return [str(bin_path)]
        except (OSError, subprocess.SubprocessError):
            if tmp_bin is not None:
                try:
                    tmp_bin.unlink(missing_ok=True)
                except OSError:
                    pass
    return ["swift", str(swift_src)]
