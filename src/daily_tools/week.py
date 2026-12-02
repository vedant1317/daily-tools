"""v week — what you committed across every repo (default: last 7 days)."""
from __future__ import annotations

import re
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

from .projects import get_projects
from .ui import BOLD, DIM, GREEN, RESET, copy_to_clipboard, tilde


def git_identity() -> list[str]:
    ids = []
    for key in ("user.email", "user.name"):
        r = subprocess.run(["git", "config", "--global", key], capture_output=True, text=True)
        if r.stdout.strip():
            ids.append(r.stdout.strip())
    return ids


def commits(repo: str, since: str, until: str | None, authors: list[str]) -> list[dict]:
    cmd = ["git", "-C", repo, "log", "--all", "--no-merges", f"--since={since}",
           "--date=format:%Y-%m-%d %a %H:%M", "--format=%h\x1f%ad\x1f%s\x1f%D"]
    if until:
        cmd.append(f"--until={until}")
    if authors:
        cmd += ["--regexp-ignore-case", "--perl-regexp",
                "--author=" + "|".join(re.escape(a) for a in authors)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    out = []
    for line in r.stdout.splitlines():
        parts = line.split("\x1f")
        if len(parts) >= 3:
            out.append({"sha": parts[0], "when": parts[1], "subject": parts[2]})
    return out


def cmd_week(args, cfg) -> None:
    if args.since:
        since = args.since
        label = f"since {args.since}"
    else:
        since = (date.today() - timedelta(days=args.days - 1)).isoformat()
        label = f"last {args.days} days" if args.days != 7 else "this week"
    authors = [] if args.everyone else (args.author or git_identity())

    projects = get_projects(cfg["v"])
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda p: (p, commits(p, since, args.until, authors)), projects))
    results = [(p, cs) for p, cs in results if cs]
    results.sort(key=lambda t: -len(t[1]))

    total = sum(len(cs) for _, cs in results)
    days = Counter(c["when"][:14] for _, cs in results for c in cs)

    if args.md or args.copy:
        lines = [f"## Work log — {label} ({total} commits, {len(results)} repos)", ""]
        for p, cs in results:
            lines.append(f"**{Path(p).name}** ({len(cs)})")
            seen = set()
            for c in cs:
                if c["subject"] in seen:
                    continue
                seen.add(c["subject"])
                lines.append(f"- {c['subject']}")
            lines.append("")
        text = "\n".join(lines).rstrip() + "\n"
        if args.copy:
            copy_to_clipboard(text)
            print(f"{GREEN}copied markdown summary ({total} commits){RESET}")
        if args.md:
            print(text)
        return

    if not results:
        who = "anyone" if args.everyone else " / ".join(authors) or "you"
        print(f"no commits by {who} {label}")
        return
    print(f"{BOLD}{label}{RESET}: {total} commits across {len(results)} repos\n")
    for p, cs in results:
        print(f"{BOLD}{Path(p).name}{RESET} {DIM}{tilde(p)} · {len(cs)}{RESET}")
        for c in cs[: args.limit]:
            print(f"  {DIM}{c['when'][5:]}{RESET}  {c['subject'][:90]}")
        if len(cs) > args.limit:
            print(f"  {DIM}… {len(cs) - args.limit} more{RESET}")
        print()
    if days:
        busiest, n = days.most_common(1)[0]
        d = datetime.strptime(busiest[:10], "%Y-%m-%d")
        print(f"{DIM}busiest day: {d:%a %d %b} ({n} commits) · --md or --copy for a pasteable summary{RESET}")


def register(sub) -> None:
    s = sub.add_parser("week", help="your commits across all repos")
    s.add_argument("--days", type=int, default=7)
    s.add_argument("--since", help="e.g. 2026-11-01 or '2 weeks ago'")
    s.add_argument("--until")
    s.add_argument("--author", action="append", help="match this author (repeatable)")
    s.add_argument("--everyone", action="store_true", help="all authors")
    s.add_argument("--limit", type=int, default=8, help="commits shown per repo")
    s.add_argument("--md", action="store_true", help="print a markdown summary")
    s.add_argument("--copy", action="store_true", help="copy the markdown summary")
    s.set_defaults(fn=cmd_week)
