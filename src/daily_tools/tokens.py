"""Claude Code token usage, read from the local transcripts in ~/.claude/projects.

Every assistant response is logged with its usage; one response can appear on
several lines (one per content block), so rows are de-duplicated by
(message id, request id). Files are read incrementally: only bytes appended
since the last run are parsed, so refreshing every few seconds is cheap.

Counts Claude Code sessions (CLI, desktop Code tab, subagents) on this Mac.
claude.ai chat usage is not logged locally, so it is not included.
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from .config import DATA_DIR, HOME
from .ui import BOLD, DIM, RESET, tilde

DB_PATH = DATA_DIR / "tokens.db"
ROOTS = [HOME / ".claude" / "projects", HOME / ".config" / "claude" / "projects"]
BLOCK_HOURS = 5  # Claude plans meter usage in rolling 5-hour sessions


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript("""
        CREATE TABLE IF NOT EXISTS usage(
            msg_id TEXT NOT NULL, req_id TEXT NOT NULL, ts REAL NOT NULL,
            model TEXT, project TEXT, session TEXT,
            input INTEGER, output INTEGER, cache_write INTEGER, cache_read INTEGER,
            PRIMARY KEY (msg_id, req_id));
        CREATE INDEX IF NOT EXISTS usage_ts ON usage(ts);
        CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, offset INTEGER, size INTEGER);
    """)
    return con


def _ts(s: str) -> float | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return None


_ROOTS: dict[str, str] = {}


def project_of(cwd: str) -> str:
    """Group by git repo root, so work in a repo's subfolders counts once."""
    if cwd not in _ROOTS:
        p = Path(cwd)
        root = next((q for q in (p, *p.parents) if (q / ".git").exists()), p)
        _ROOTS[cwd] = tilde(root)
    return _ROOTS[cwd]


def _row(line: bytes, fallback_project: str) -> tuple | None:
    if b'"usage"' not in line:
        return None
    try:
        d = json.loads(line)
    except ValueError:
        return None
    if d.get("type") != "assistant":
        return None
    m = d.get("message") or {}
    u = m.get("usage")
    model = m.get("model")
    if not isinstance(u, dict) or not m.get("id") or model == "<synthetic>":
        return None
    ts = _ts(d.get("timestamp", ""))
    if ts is None:
        return None
    cwd = d.get("cwd")
    project = project_of(cwd) if cwd else fallback_project
    return (m["id"], d.get("requestId") or "", ts, model, project, d.get("sessionId"),
            u.get("input_tokens") or 0, u.get("output_tokens") or 0,
            u.get("cache_creation_input_tokens") or 0, u.get("cache_read_input_tokens") or 0)


def index(con: sqlite3.Connection) -> int:
    """Parse new transcript bytes into the DB. Returns rows added."""
    known = {p: (o, s) for p, o, s in con.execute("SELECT path, offset, size FROM files")}
    added = 0
    for root in ROOTS:
        if not root.is_dir():
            continue
        for f in root.rglob("*.jsonl"):
            try:
                size = f.stat().st_size
            except OSError:
                continue
            path = str(f)
            offset, old_size = known.get(path, (0, 0))
            if size == old_size and offset == size:
                continue
            if size < offset:  # file was rewritten
                offset = 0
            fallback = f.relative_to(root).parts[0]
            with f.open("rb") as fh:
                fh.seek(offset)
                chunk = fh.read()
            end = chunk.rfind(b"\n") + 1  # leave a half-written last line for next time
            rows = [r for line in chunk[:end].splitlines() if (r := _row(line, fallback))]
            if rows:
                cur = con.executemany("INSERT OR IGNORE INTO usage VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
                added += cur.rowcount
            con.execute("INSERT OR REPLACE INTO files VALUES (?,?,?)", (path, offset + end, size))
    con.commit()
    return added


# ------------------------------------------------------------------ queries

SUMS = "COALESCE(SUM(input),0), COALESCE(SUM(output),0), COALESCE(SUM(cache_write),0), " \
       "COALESCE(SUM(cache_read),0), COUNT(*)"


def totals(con, since: float, until: float | None = None) -> dict:
    q = f"SELECT {SUMS} FROM usage WHERE ts >= ?" + (" AND ts < ?" if until else "")
    i, o, cw, cr, n = con.execute(q, (since, until) if until else (since,)).fetchone()
    return {"input": i, "output": o, "cache_write": cw, "cache_read": cr, "responses": n,
            "fresh": i + o + cw, "all": i + o + cw + cr}


def grouped(con, column: str, since: float, limit: int = 8) -> list[tuple[str, dict]]:
    rows = con.execute(
        f"SELECT {column}, {SUMS} FROM usage WHERE ts >= ? GROUP BY {column} "
        f"ORDER BY SUM(input + output + cache_write) DESC LIMIT ?", (since, limit)).fetchall()
    return [(k or "?", {"input": i, "output": o, "cache_write": cw, "cache_read": cr,
                        "responses": n, "fresh": i + o + cw, "all": i + o + cw + cr})
            for k, i, o, cw, cr, n in rows]


def start_of_day(days_ago: int = 0) -> float:
    d = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_ago)
    return d.timestamp()


def start_of_month() -> float:
    return datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()


def current_block(con) -> tuple[float, float] | None:
    """Current 5-hour session window (start, end), or None if idle.

    A window starts at the hour of the first message after the previous window
    ended, and lasts BLOCK_HOURS."""
    now = time.time()
    span = BLOCK_HOURS * 3600
    stamps = [t for (t,) in con.execute("SELECT ts FROM usage WHERE ts >= ? ORDER BY ts", (now - 2 * span,))]
    start = None
    for t in stamps:
        if start is None or t >= start + span:
            start = t - (t % 3600)  # floor to the hour
    if start is None or now >= start + span:
        return None
    return start, start + span


def fmt(n: float) -> str:
    if n >= 1e9:
        return f"{n / 1e9:.2f}B"
    if n >= 1e6:
        return f"{n / 1e6:.1f}M"
    if n >= 1e3:
        return f"{n / 1e3:.0f}K"
    return str(int(n))


def short_model(m: str) -> str:
    return m.removeprefix("claude-")


# ------------------------------------------------------------------ CLI

def cmd_tokens(args, cfg) -> None:
    con = connect()
    t0 = time.time()
    added = index(con)
    if args.verbose:
        print(f"{DIM}indexed {added} new responses in {time.time() - t0:.1f}s{RESET}", file=sys.stderr)

    def line(label: str, t: dict, extra: str = "") -> None:
        print(f"{BOLD}{label:<14}{RESET}{fmt(t['fresh']):>8}   "
              f"{DIM}in {fmt(t['input'])} · out {fmt(t['output'])} · cache write {fmt(t['cache_write'])}"
              f" · cache read {fmt(t['cache_read'])} · {t['responses']} responses{RESET}{extra}")

    blk = current_block(con)
    if blk:
        left = int(blk[1] - time.time())
        line("5h window", totals(con, blk[0]), f"  {DIM}resets in {left // 3600}h {left % 3600 // 60:02d}m{RESET}")
    else:
        print(f"{BOLD}{'5h window':<14}{RESET}{'idle':>8}")
    line("today", totals(con, start_of_day()))
    line("last 7 days", totals(con, start_of_day(6)))
    line("this month", totals(con, start_of_month()))
    line("all time", totals(con, 0))

    since = start_of_day(args.days - 1)
    print(f"\n{BOLD}by model{RESET} {DIM}(last {args.days}d){RESET}")
    for k, t in grouped(con, "model", since):
        print(f"  {fmt(t['fresh']):>8}  {short_model(k)}  {DIM}out {fmt(t['output'])}{RESET}")
    print(f"\n{BOLD}by project{RESET} {DIM}(last {args.days}d){RESET}")
    for k, t in grouped(con, "project", since):
        print(f"  {fmt(t['fresh']):>8}  {k}")
    print(f"\n{BOLD}by day{RESET}")
    peak = max((totals(con, start_of_day(d), start_of_day(d - 1) if d else None)["fresh"]
                for d in range(args.days)), default=0) or 1
    for d in range(args.days - 1, -1, -1):
        t = totals(con, start_of_day(d), start_of_day(d - 1) if d else None)
        bar = "█" * round(24 * t["fresh"] / peak)
        day = datetime.fromtimestamp(start_of_day(d)).strftime("%a %d %b")
        print(f"  {day}  {fmt(t['fresh']):>7}  {bar}")
    print(f"\n{DIM}headline = input + output + cache writes; cache reads (re-reading context) "
          f"are listed separately. Claude Code only, not claude.ai chats.{RESET}")


def register(sub) -> None:
    s = sub.add_parser("tokens", help="Claude Code token usage (today, 5h window, week, month)")
    s.add_argument("--days", type=int, default=7, help="range for the breakdowns (default 7)")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(fn=cmd_tokens)
