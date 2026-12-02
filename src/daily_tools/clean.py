"""v clean — find regenerable junk and delete only what you pick.

Project junk (anywhere under project_roots):
  node_modules, .next, .nuxt, .turbo, .parcel-cache, .svelte-kit, .angular, .expo
  .venv / venv / env            only if it really is a virtualenv (has pyvenv.cfg)
  dist / build / out / target   only inside a git repo AND gitignored there
Global caches: Xcode DerivedData, Homebrew, npm, pnpm, pip, uv, Yarn.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .config import HOME, expand
from .ui import BOLD, DIM, GREEN, RED, RESET, YELLOW, confirm, die, human, parse_selection, tilde

ALWAYS = {"node_modules", ".next", ".nuxt", ".turbo", ".parcel-cache", ".svelte-kit", ".angular", ".expo"}
VENVS = {".venv", "venv", "env"}
BUILDS = {"dist", "build", "out", "target"}
MAX_DEPTH = 6
REGEN_HINT = {
    "node_modules": "npm/pnpm install", ".venv": "uv sync / pip install", "venv": "pip install",
    "env": "pip install", "dist": "rebuild", "build": "rebuild", "out": "rebuild", "target": "rebuild",
}


@dataclass
class Item:
    label: str
    path: Path
    size: int = 0
    idle_days: int | None = None  # how long since the owning project was touched
    command: list[str] | None = None  # cache cleaned by a tool instead of rm -rf
    note: str = ""
    kind: str = "project"
    extra: dict = field(default_factory=dict)


def _git_root(d: Path) -> Path | None:
    for p in (d, *d.parents):
        if (p / ".git").exists():
            return p
        if p == HOME:
            return None
    return None


def _ignored_in_git(path: Path) -> bool:
    root = _git_root(path.parent)
    if not root:
        return False
    r = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", str(path)], capture_output=True)
    return r.returncode == 0


def scan_project_junk(vcfg: dict) -> list[Item]:
    ignore = set(vcfg["ignore"]) - ALWAYS - VENVS
    seen: set[str] = set()
    items: list[Item] = []

    def walk(d: str, level: int) -> None:
        real = os.path.realpath(d)
        if real in seen:
            return
        seen.add(real)
        try:
            entries = list(os.scandir(d))
        except OSError:
            return
        for e in entries:
            try:
                if not e.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            p = Path(e.path)
            if e.name in ALWAYS:
                items.append(Item(e.name, p))
                continue
            if e.name in VENVS and (p / "pyvenv.cfg").exists():
                items.append(Item(e.name, p))
                continue
            if e.name in BUILDS and _ignored_in_git(p):
                items.append(Item(e.name, p))
                continue
            if e.name.startswith(".") or e.name in ignore or level >= MAX_DEPTH:
                continue
            walk(e.path, level + 1)

    for root in vcfg["project_roots"]:
        walk(str(expand(root)), 0)
    return items


def global_caches() -> list[Item]:
    def has(cmd: str) -> bool:
        return shutil.which(cmd) is not None

    candidates = [
        ("Xcode DerivedData", HOME / "Library/Developer/Xcode/DerivedData", None, ""),
        ("Homebrew cache", HOME / "Library/Caches/Homebrew",
         ["brew", "cleanup", "--prune=all", "-s"] if has("brew") else None,
         "also removes old installed versions"),
        ("npm cache", HOME / ".npm/_cacache", ["npm", "cache", "clean", "--force"] if has("npm") else None, ""),
        ("pnpm store", HOME / "Library/pnpm/store", ["pnpm", "store", "prune"] if has("pnpm") else None,
         "prunes only packages no project uses"),
        ("pip cache", HOME / "Library/Caches/pip", None, ""),
        ("uv cache", HOME / ".cache/uv", ["uv", "cache", "clean"] if has("uv") else None, ""),
        ("Yarn cache", HOME / "Library/Caches/Yarn", None, ""),
    ]
    return [Item(label, path, command=cmd, note=note, kind="cache")
            for label, path, cmd, note in candidates if path.is_dir()]


def du_bytes(path: Path) -> int:
    r = subprocess.run(["du", "-sk", str(path)], capture_output=True, text=True)
    try:
        return int(r.stdout.split()[0]) * 1024
    except (IndexError, ValueError):
        return 0


def idle_days(project_dir: Path) -> int | None:
    root = _git_root(project_dir)
    ts = None
    if root:
        r = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%ct"], capture_output=True, text=True)
        if r.stdout.strip().isdigit():
            ts = int(r.stdout.strip())
    try:
        # recent edits count too, not just commits
        mtimes = [f.stat().st_mtime for f in project_dir.iterdir()
                  if f.name not in ALWAYS | VENVS | BUILDS and not f.name.startswith(".")]
        if mtimes:
            ts = max(ts or 0, max(mtimes))
    except OSError:
        pass
    return None if ts is None else int((time.time() - ts) // 86400)


def measure(items: list[Item]) -> None:
    def one(it: Item) -> None:
        it.size = du_bytes(it.path)
        if it.kind == "project":
            it.idle_days = idle_days(it.path.parent)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(one, items))


def show(items: list[Item]) -> None:
    for i, it in enumerate(items, 1):
        if it.kind == "cache":
            where = f"{BOLD}{it.label}{RESET}"
            extra = f"{DIM}{it.note}{RESET}" if it.note else ""
        else:
            where = f"{it.label:<13} {tilde(it.path.parent)}"
            age = it.idle_days
            extra = "" if age is None else (f"{YELLOW}idle {age}d{RESET}" if age >= 60 else f"{DIM}active {age}d ago{RESET}")
        print(f" {BOLD}{i:>3}{RESET} {human(it.size):>7}  {where}  {extra}")


def delete(it: Item) -> tuple[bool, str]:
    if it.command:
        r = subprocess.run(it.command, capture_output=True, text=True)
        return r.returncode == 0, (r.stderr.strip().splitlines() or [""])[-1]
    p = it.path
    if p.is_symlink() or not str(p).startswith(str(HOME) + "/"):
        return False, "refusing: outside home or symlink"
    if it.kind == "cache":  # keep the cache dir itself, empty its contents
        for child in p.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)
    else:
        shutil.rmtree(p, ignore_errors=True)
    return not p.exists() or it.kind == "cache", ""


def cmd_clean(args, cfg) -> None:
    print(f"{DIM}scanning…{RESET}", file=sys.stderr)
    items = scan_project_junk(cfg["v"]) + ([] if args.no_caches else global_caches())
    measure(items)
    min_bytes = args.min_mb * 1024 * 1024
    items = [it for it in items if it.size >= min_bytes]
    items.sort(key=lambda it: -it.size)
    if not items:
        print(f"{GREEN}nothing over {args.min_mb}MB to clean{RESET}")
        return

    show(items)
    total = sum(it.size for it in items)
    idle = [i for i, it in enumerate(items) if it.kind == "project" and (it.idle_days or 0) >= args.idle]
    idle_total = sum(items[i].size for i in idle)
    print(f"\n {BOLD}{human(total)}{RESET} reclaimable in {len(items)} items · "
          f"{len(idle)} in projects idle ≥{args.idle}d ({human(idle_total)})")
    if args.dry_run:
        return

    sel = args.select
    if sel is None:
        if not sys.stdin.isatty():
            die("not a terminal: pass --select (e.g. --select idle -y) or use --dry-run")
        sel = input("\ndelete which? numbers (1,3-5) · idle · all · blank to cancel: ").strip()
    if not sel:
        print("cancelled")
        return
    if sel == "all":
        chosen = list(range(len(items)))
    elif sel == "idle":
        chosen = idle
    else:
        try:
            chosen = parse_selection(sel, len(items))
        except ValueError as e:
            die(str(e))
    if not chosen:
        print("nothing selected")
        return

    picked = [items[i] for i in chosen]
    size = sum(it.size for it in picked)
    for it in picked:
        hint = REGEN_HINT.get(it.label, "")
        print(f"   {human(it.size):>7}  {tilde(it.path) if it.kind == 'project' else it.label}"
              f"  {DIM}{'→ ' + hint if hint else ''}{RESET}")
    if not args.yes and not confirm(f"permanently delete {len(picked)} item(s), {human(size)}? "
                                    f"(all regenerable)"):
        print("cancelled")
        return

    freed = 0
    for it in picked:
        ok, err = delete(it)
        if ok:
            freed += it.size
        else:
            print(f"  {RED}failed:{RESET} {tilde(it.path)} {DIM}{err}{RESET}")
    print(f"{GREEN}freed ~{human(freed)}{RESET}")


def register(sub) -> None:
    s = sub.add_parser("clean", help="delete regenerable junk (node_modules, .venv, caches)")
    s.add_argument("-n", "--dry-run", action="store_true", help="list only")
    s.add_argument("--select", help="non-interactive pick: '1,3-5', 'idle' or 'all'")
    s.add_argument("-y", "--yes", action="store_true", help="skip the final confirmation")
    s.add_argument("--idle", type=int, default=60, metavar="DAYS", help="what counts as idle (default 60)")
    s.add_argument("--min-mb", type=int, default=20, help="hide items smaller than this (default 20)")
    s.add_argument("--no-caches", action="store_true", help="only project folders")
    s.set_defaults(fn=cmd_clean)
