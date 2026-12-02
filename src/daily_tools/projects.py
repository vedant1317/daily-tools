"""Find git repos under the configured roots (cached for a day)."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .config import DATA_DIR, expand
from .ui import tilde

PROJECTS_CACHE = DATA_DIR / "projects.json"
CACHE_TTL = 24 * 3600


def scan_projects(vcfg: dict) -> list[str]:
    ignore = set(vcfg["ignore"])
    depth = int(vcfg["scan_depth"])
    found: set[str] = set()

    def walk(d: str, level: int) -> None:
        try:
            entries = list(os.scandir(d))
        except OSError:
            return
        if any(e.name == ".git" for e in entries):
            found.add(d)
            return  # don't descend into a repo
        if level >= depth:
            return
        for e in entries:
            if e.name.startswith(".") or e.name in ignore:
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    walk(e.path, level + 1)
            except OSError:
                continue

    for root in vcfg["project_roots"]:
        walk(str(expand(root)), 0)
    return sorted(found, key=lambda p: Path(p).name.lower())


def get_projects(vcfg: dict, refresh: bool = False) -> list[str]:
    if not refresh and PROJECTS_CACHE.exists():
        data = json.loads(PROJECTS_CACHE.read_text())
        if time.time() - data.get("scanned_at", 0) < CACHE_TTL:
            return data["projects"]
    projects = scan_projects(vcfg)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PROJECTS_CACHE.write_text(json.dumps({"scanned_at": time.time(), "projects": projects}))
    return projects


def _subsequence(q: str, s: str) -> bool:
    it = iter(s)
    return all(c in it for c in q)


def score(query: str, path: str) -> int:
    q = query.lower()
    name = Path(path).name.lower()
    rel = tilde(path).lower()
    if name == q:
        return 100
    if name.startswith(q):
        return 80
    if q in name:
        return 60
    if q in rel:
        return 40
    if _subsequence(q, name):
        return 20
    return 0
