"""dlsort — keep ~/Downloads tidy.

  1. Loose files at the top of Downloads move into category folders
     (Documents/, Images/, Code/, …) once they are min_age_minutes old.
  2. Files in category folders older than archive_after_days move to
     _Archive/YYYY-MM/<Category>/.
  3. macOS screenshots get renamed to 2026-11-28_151336.png.

Folders, hidden files and in-progress downloads are never touched. Every move
is journaled, so `dlsort --undo` reverts the last run.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from .config import DATA_DIR, expand, load

JOURNAL = DATA_DIR / "dlsort-journal.jsonl"
ARCHIVE = "_Archive"
OTHER = "Other"
PARTIAL_SUFFIXES = {".crdownload", ".part", ".download", ".partial", ".tmp", ".opdownload"}
SCREENSHOT_RE = re.compile(
    r"^(?:Screenshot|Screen Shot|Screen Recording) (\d{4}-\d{2}-\d{2}) at "
    r"(\d{1,2})\.(\d{2})\.(\d{2})[\s ]?([AP]M)?(?: \(\d+\))?$"
)


def added_at(p: Path) -> float:
    """When the file arrived on this disk (birthtime survives moves on the same volume)."""
    st = p.stat()
    return getattr(st, "st_birthtime", st.st_mtime)


def screenshot_name(p: Path) -> str | None:
    m = SCREENSHOT_RE.match(p.stem)
    if not m:
        return None
    date, h, mi, s, ampm = m.groups()
    h = int(h)
    if ampm == "PM" and h != 12:
        h += 12
    elif ampm == "AM" and h == 12:
        h = 0
    return f"{date}_{h:02d}{mi}{s}{p.suffix.lower()}"


def unique(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem, suf, n = dest.stem, dest.suffix, 2
    while (cand := dest.with_name(f"{stem} ({n}){suf}")).exists():
        n += 1
    return cand


class Sorter:
    def __init__(self, cfg: dict, dry_run: bool, verbose: bool) -> None:
        self.root = expand(cfg["folder"])
        self.min_age = float(cfg["min_age_minutes"]) * 60
        self.archive_age = float(cfg["archive_after_days"]) * 86400
        self.rename = bool(cfg["rename_screenshots"])
        self.categories = {name: {e.lower().lstrip(".") for e in exts}
                           for name, exts in cfg["categories"].items()}
        self.ext_map = {e: name for name, exts in self.categories.items() for e in exts}
        self.dry = dry_run
        self.verbose = verbose
        self.run_id = datetime.now().isoformat(timespec="seconds")
        self.moves: list[tuple[Path, Path]] = []
        self.now = time.time()

    def category(self, p: Path) -> str:
        return self.ext_map.get(p.suffix.lower().lstrip("."), OTHER)

    def managed_dirs(self) -> set[str]:
        return set(self.categories) | {OTHER, ARCHIVE}

    def move(self, src: Path, dest: Path) -> None:
        dest = unique(dest)
        self.moves.append((src, dest))
        if self.verbose or self.dry:
            print(f"{'would move' if self.dry else 'moved'}: {src.relative_to(self.root)} "
                  f"→ {dest.relative_to(self.root)}")
        if self.dry:
            return
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.rename(src, dest)  # same volume: atomic, keeps birthtime
        with JOURNAL.open("a") as f:
            f.write(json.dumps({"run": self.run_id, "src": str(src), "dst": str(dest)}) + "\n")

    def target_name(self, p: Path) -> str:
        if self.rename and (new := screenshot_name(p)):
            return new
        return p.name

    def archive_dir(self, p: Path, cat: str) -> Path:
        month = datetime.fromtimestamp(added_at(p)).strftime("%Y-%m")
        return self.root / ARCHIVE / month / cat

    def run(self) -> int:
        if not self.root.is_dir():
            print(f"{self.root} not found", file=sys.stderr)
            return 1
        DATA_DIR.mkdir(parents=True, exist_ok=True)

        # 1. loose files at the top level
        for p in sorted(self.root.iterdir()):
            if p.name.startswith(".") or p.is_symlink() or not p.is_file():
                continue
            if p.suffix.lower() in PARTIAL_SUFFIXES:
                continue
            age = self.now - added_at(p)
            if age < self.min_age:
                continue
            cat = self.category(p)
            base = self.archive_dir(p, cat) if age > self.archive_age else self.root / cat
            self.move(p, base / self.target_name(p))

        # 2. age out files already in category folders
        for cat in sorted(self.managed_dirs() - {ARCHIVE}):
            d = self.root / cat
            if not d.is_dir():
                continue
            for p in sorted(d.iterdir()):
                if p.name.startswith(".") or not p.is_file():
                    continue
                if self.now - added_at(p) > self.archive_age:
                    self.move(p, self.archive_dir(p, cat) / p.name)

        verb = "would move" if self.dry else "moved"
        if self.moves or self.verbose or self.dry:
            print(f"[{self.run_id}] {verb} {len(self.moves)} file(s)")
        return 0


def undo_last() -> int:
    if not JOURNAL.exists():
        print("nothing to undo")
        return 0
    entries = [json.loads(line) for line in JOURNAL.read_text().splitlines() if line.strip()]
    undone = {e["undo"] for e in entries if "undo" in e}
    runs = [e["run"] for e in entries if "run" in e and e["run"] not in undone]
    if not runs:
        print("nothing to undo")
        return 0
    last = runs[-1]
    moves = [e for e in entries if e.get("run") == last]
    restored = skipped = 0
    for e in reversed(moves):
        src, dst = Path(e["src"]), Path(e["dst"])
        if dst.exists() and not src.exists():
            src.parent.mkdir(parents=True, exist_ok=True)
            os.rename(dst, src)
            restored += 1
        else:
            skipped += 1
    with JOURNAL.open("a") as f:
        f.write(json.dumps({"undo": last}) + "\n")
    print(f"undid run {last}: restored {restored}, skipped {skipped} (moved/deleted since)")
    return 0


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="dlsort", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-n", "--dry-run", action="store_true", help="show what would move")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--undo", action="store_true", help="revert the last run")
    args = ap.parse_args(argv)
    if args.undo:
        sys.exit(undo_last())
    cfg = load()["dlsort"]
    try:
        sys.exit(Sorter(cfg, args.dry_run, args.verbose).run())
    except PermissionError as e:
        print(f"permission denied: {e}\n"
              "macOS is blocking access to Downloads for this process. Grant Full Disk "
              "Access (System Settings → Privacy & Security) to the python binary shown "
              "in the README, then reload the agent.", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
