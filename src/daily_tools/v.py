"""v — personal launcher CLI.

  v proj [query]      open a git repo in your editor (fuzzy match; --path prints it)
  v repos             which repos have uncommitted / unpushed work
  v ports             what is listening on which port (and from which folder)
  v kill PORT         stop whatever is listening on PORT
  v env [DIR]         compare .env with .env.example, check .env is gitignored
  v clip [query]      search clipboard history (-c N copies result N)
  v snip [name]       list snippets / copy one
  v sort [...]        run the Downloads sorter (same flags as `dlsort`)
  v run ALIAS         run an alias from config (also just `v ALIAS`)
  v config            open the config file
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import clipdb
from .config import CONFIG_PATH, DATA_DIR, HOME, expand, load

SUBCOMMANDS = {"proj", "p", "repos", "ports", "kill", "env", "clip", "snip", "sort", "run", "config"}
PROJECTS_CACHE = DATA_DIR / "projects.json"
CACHE_TTL = 24 * 3600

BOLD, DIM, RED, GREEN, YELLOW, RESET = (
    ("\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[33m", "\033[0m")
    if sys.stdout.isatty()
    else ("",) * 6
)


def tilde(p: str | Path) -> str:
    s = str(p)
    return "~" + s[len(str(HOME)):] if s.startswith(str(HOME)) else s


def die(msg: str, code: int = 1) -> None:
    print(f"{RED}{msg}{RESET}", file=sys.stderr)
    sys.exit(code)


def confirm(prompt: str) -> bool:
    if not sys.stdin.isatty():
        return False
    return input(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")


def copy_to_clipboard(text: str) -> None:
    subprocess.run(["pbcopy"], input=text.encode(), check=True)


# ---------------------------------------------------------------- projects

def scan_projects(cfg: dict) -> list[str]:
    ignore = set(cfg["ignore"])
    depth = int(cfg["scan_depth"])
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

    for root in cfg["project_roots"]:
        walk(str(expand(root)), 0)
    return sorted(found, key=lambda p: Path(p).name.lower())


def get_projects(cfg: dict, refresh: bool = False) -> list[str]:
    if not refresh and PROJECTS_CACHE.exists():
        data = json.loads(PROJECTS_CACHE.read_text())
        if time.time() - data.get("scanned_at", 0) < CACHE_TTL:
            return data["projects"]
    projects = scan_projects(cfg)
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


def pick(matches: list[str]) -> str | None:
    for i, p in enumerate(matches, 1):
        print(f"  {BOLD}{i:>2}{RESET}  {Path(p).name}  {DIM}{tilde(p)}{RESET}", file=sys.stderr)
    if not sys.stdin.isatty():
        return None
    choice = input("which? ").strip()
    if choice.isdigit() and 1 <= int(choice) <= len(matches):
        return matches[int(choice) - 1]
    return None


def cmd_proj(args, cfg) -> None:
    vcfg = cfg["v"]
    projects = get_projects(vcfg, refresh=args.refresh)
    if not args.query:
        for p in projects:
            print(f"{Path(p).name:<32} {DIM}{tilde(p)}{RESET}")
        return

    def ranked(projs):
        scored = sorted(((score(args.query, p), p) for p in projs), key=lambda t: -t[0])
        scored = [t for t in scored if t[0] > 0]
        if not scored:
            return []
        top = scored[0][0]
        return [p for s, p in scored if s == top]

    best = ranked(projects)
    if not best and not args.refresh:  # maybe it's a new repo: rescan once
        best = ranked(get_projects(vcfg, refresh=True))
    if not best:
        die(f"no repo matches '{args.query}' (try `v proj --refresh`)")
    target = best[0] if len(best) == 1 else pick(best)
    if not target:
        sys.exit(1)

    if args.path:
        print(target)
        return
    editor = vcfg["editor"]
    if shutil.which(editor):
        subprocess.run([editor, target])
    else:
        subprocess.run(["open", target])
    print(f"opened {BOLD}{Path(target).name}{RESET} {DIM}{tilde(target)}{RESET}")


# ---------------------------------------------------------------- repos

def repo_status(path: str, fetch: bool) -> dict:
    info = {"path": path, "branch": "?", "changes": 0, "ahead": 0, "behind": 0,
            "upstream": False, "error": None}
    try:
        if fetch:
            subprocess.run(["git", "-C", path, "fetch", "--quiet"], timeout=20,
                           capture_output=True)
        out = subprocess.run(["git", "-C", path, "status", "--porcelain=v2", "--branch"],
                             capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        info["error"] = "timeout"
        return info
    if out.returncode != 0:
        info["error"] = out.stderr.strip().splitlines()[-1] if out.stderr.strip() else "git error"
        return info
    for line in out.stdout.splitlines():
        if line.startswith("# branch.head "):
            info["branch"] = line.split(" ", 2)[2]
        elif line.startswith("# branch.upstream "):
            info["upstream"] = True
        elif line.startswith("# branch.ab "):
            a, b = line.split()[2:4]
            info["ahead"], info["behind"] = int(a), abs(int(b))
        elif not line.startswith("#"):
            info["changes"] += 1
    return info


def cmd_repos(args, cfg) -> None:
    projects = get_projects(cfg["v"], refresh=args.refresh)
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda p: repo_status(p, args.fetch), projects))

    shown = 0
    for r in results:
        dirty = r["changes"] or r["ahead"] or r["behind"] or r["error"] or not r["upstream"]
        if not dirty and not args.all:
            continue
        shown += 1
        flags = []
        if r["error"]:
            flags.append(f"{RED}{r['error']}{RESET}")
        if r["changes"]:
            flags.append(f"{YELLOW}{r['changes']} changed{RESET}")
        if r["ahead"]:
            flags.append(f"{GREEN}↑{r['ahead']} unpushed{RESET}")
        if r["behind"]:
            flags.append(f"{RED}↓{r['behind']} behind{RESET}")
        if not r["upstream"] and not r["error"]:
            flags.append(f"{DIM}no upstream{RESET}")
        if not flags:
            flags.append(f"{GREEN}clean{RESET}")
        print(f"{BOLD}{Path(r['path']).name:<26}{RESET} {r['branch']:<16} {'  '.join(flags)}"
              f"  {DIM}{tilde(r['path'])}{RESET}")
    total = len(results)
    if not shown:
        print(f"{GREEN}all {total} repos clean and pushed{RESET}")
    else:
        hint = "" if args.fetch else " (local view; add --fetch to check remotes)"
        print(f"{DIM}{shown}/{total} repos need attention{hint}{RESET}")


# ---------------------------------------------------------------- ports

def _lsof_fields(args: list[str]) -> list[dict]:
    """Parse `lsof -F` output into one dict per (process, file) record."""
    out = subprocess.run(["lsof", *args], capture_output=True, text=True).stdout
    records, proc = [], {}
    for line in out.splitlines():
        if not line:
            continue
        tag, val = line[0], line[1:]
        if tag == "p":
            proc = {"pid": int(val)}
        elif tag == "c":
            proc["cmd"] = val
        elif tag == "n":
            records.append({**proc, "name": val})
    return records


def _cwds(pids: list[int]) -> dict[int, str]:
    if not pids:
        return {}
    recs = _lsof_fields(["-a", "-d", "cwd", "-p", ",".join(map(str, pids)), "-Fpn"])
    return {r["pid"]: r["name"] for r in recs}


def listeners(port: int | None = None) -> list[dict]:
    spec = f"-iTCP:{port}" if port else "-iTCP"
    recs = _lsof_fields(["-nP", spec, "-sTCP:LISTEN", "-Fpcn"])
    seen, rows = set(), []
    for r in recs:
        p = r["name"].rsplit(":", 1)[-1]
        if not p.isdigit():
            continue
        key = (r["pid"], int(p))
        if key in seen:
            continue
        seen.add(key)
        rows.append({"pid": r["pid"], "cmd": r.get("cmd", "?"), "port": int(p),
                     "addr": r["name"].rsplit(":", 1)[0]})
    cwds = _cwds(sorted({r["pid"] for r in rows}))
    for r in rows:
        r["cwd"] = cwds.get(r["pid"], "")
    return sorted(rows, key=lambda r: r["port"])


def cmd_ports(args, cfg) -> None:
    rows = listeners()
    if not rows:
        print("nothing listening")
        return
    print(f"{BOLD}{'PORT':<7}{'PID':<8}{'COMMAND':<18}{'BIND':<12}FOLDER{RESET}")
    for r in rows:
        bind = "local" if r["addr"] in ("127.0.0.1", "[::1]", "localhost") else r["addr"]
        cwd = tilde(r["cwd"]) if r["cwd"] not in ("", "/") else ""
        print(f"{r['port']:<7}{r['pid']:<8}{r['cmd'][:17]:<18}{bind:<12}{DIM}{cwd}{RESET}")


def cmd_kill(args, cfg) -> None:
    rows = listeners(args.port)
    if not rows:
        die(f"nothing is listening on :{args.port}")
    pids = sorted({r["pid"] for r in rows})
    for r in {r["pid"]: r for r in rows}.values():
        print(f"  pid {r['pid']}  {r['cmd']}  {DIM}{tilde(r['cwd'])}{RESET}")
    if not args.yes and not confirm(f"stop {len(pids)} process(es) on :{args.port}?"):
        sys.exit(1)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.time() + 3
    alive = pids
    while alive and time.time() < deadline:
        time.sleep(0.2)
        alive = [p for p in alive if _alive(p)]
    for pid in alive:
        os.kill(pid, signal.SIGKILL)
    print(f"{GREEN}:{args.port} is free{RESET}" + (f" {DIM}(force-killed {alive}){RESET}" if alive else ""))


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


# ---------------------------------------------------------------- env

EXAMPLE_NAMES = (".env.example", ".env.sample", ".env.template", ".env.dist")


def parse_env(path: Path) -> dict[str, str]:
    keys = {}
    for raw in path.read_text(errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:]
        k, _, v = line.partition("=")
        k = k.strip()
        if k.replace("_", "").isalnum():
            keys[k] = v.strip().strip("'\"")
    return keys


def cmd_env(args, cfg) -> None:
    d = Path(args.dir).expanduser().resolve()
    env = d / ".env"
    example = next((d / n for n in EXAMPLE_NAMES if (d / n).exists()), None)
    problems = 0
    print(f"{BOLD}{tilde(d)}{RESET}")

    if not env.exists():
        print(f"  {YELLOW}no .env{RESET}" + (f" — create it from {example.name}" if example else ""))
        problems += 1
    if not example:
        print(f"  {YELLOW}no .env.example{RESET} — others (and future you) won't know which keys exist")
        problems += 1

    if env.exists():
        actual = parse_env(env)
        empty = [k for k, v in actual.items() if not v]
        if example:
            expected = parse_env(example)
            missing = [k for k in expected if k not in actual]
            extra = [k for k in actual if k not in expected]
            if missing:
                problems += 1
                print(f"  {RED}missing in .env:{RESET} {', '.join(missing)}")
            if extra:
                problems += 1
                print(f"  {YELLOW}not documented in {example.name}:{RESET} {', '.join(extra)}")
        if empty:
            problems += 1
            print(f"  {YELLOW}empty values:{RESET} {', '.join(empty)}")

        in_git = subprocess.run(["git", "-C", str(d), "rev-parse"], capture_output=True).returncode == 0
        if in_git:
            tracked = subprocess.run(["git", "-C", str(d), "ls-files", "--error-unmatch", ".env"],
                                     capture_output=True).returncode == 0
            ignored = subprocess.run(["git", "-C", str(d), "check-ignore", "-q", ".env"],
                                     capture_output=True).returncode == 0
            if tracked:
                problems += 1
                print(f"  {RED}{BOLD}.env is committed to git!{RESET} remove it "
                      f"(git rm --cached .env) and rotate every secret in it")
            elif not ignored:
                problems += 1
                print(f"  {RED}.env is not in .gitignore{RESET}")

    if not problems:
        print(f"  {GREEN}ok{RESET} — .env matches {example.name if example else 'example'}, gitignored")
    sys.exit(1 if problems else 0)


# ---------------------------------------------------------------- clipboard / snippets

def _age(ts: float) -> str:
    s = int(time.time() - ts)
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if s >= n:
            return f"{s // n}{unit}"
    return f"{s}s"


def cmd_clip(args, cfg) -> None:
    con = clipdb.connect()
    rows = clipdb.search(con, args.query, args.n) if args.query else clipdb.recent(con, args.n)
    if args.copy is not None:
        if not 1 <= args.copy <= len(rows):
            die(f"no result #{args.copy}")
        copy_to_clipboard(rows[args.copy - 1][1])
        print(f"{GREEN}copied #{args.copy}{RESET}")
        return
    if not rows:
        print("no clips" + (f" matching '{args.query}'" if args.query else " yet — is clipd running?"))
        return
    for i, (_, text, ts) in enumerate(rows, 1):
        one = " ⏎ ".join(text.strip().splitlines())
        print(f"{BOLD}{i:>3}{RESET} {DIM}{_age(ts):>4}{RESET}  {one[:100]}{'…' if len(one) > 100 else ''}")
    print(f"{DIM}copy one with: v clip {shlex.quote(args.query) + ' ' if args.query else ''}-c N{RESET}")


def cmd_snip(args, cfg) -> None:
    snippets = cfg["clip"].get("snippets", {})
    if not args.name:
        for k, v in snippets.items():
            print(f"{BOLD}{k:<14}{RESET} {DIM}{' ⏎ '.join(v.splitlines())[:80]}{RESET}")
        return
    if args.name not in snippets:
        die(f"no snippet '{args.name}' (have: {', '.join(snippets) or 'none'})")
    copy_to_clipboard(snippets[args.name])
    print(f"{GREEN}copied '{args.name}'{RESET}")


# ---------------------------------------------------------------- misc

def run_alias(name: str, extra: list[str], cfg: dict) -> None:
    aliases = cfg["v"].get("aliases", {})
    if name not in aliases:
        die(f"no alias '{name}' (have: {', '.join(aliases) or 'none'})")
    cmd = aliases[name] + ("" if not extra else " " + " ".join(map(shlex.quote, extra)))
    print(f"{DIM}→ {cmd}{RESET}", file=sys.stderr)
    sys.exit(subprocess.run(cmd, shell=True).returncode)


def cmd_config(args, cfg) -> None:
    load()  # ensures the file exists
    editor = cfg["v"]["editor"]
    subprocess.run([editor, str(CONFIG_PATH)] if shutil.which(editor) else ["open", str(CONFIG_PATH)])
    print(tilde(CONFIG_PATH))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="v", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("proj", aliases=["p"], help="open a repo in your editor")
    s.add_argument("query", nargs="?")
    s.add_argument("--path", action="store_true", help="print the path instead of opening")
    s.add_argument("--refresh", action="store_true", help="rescan for repos")
    s.set_defaults(fn=cmd_proj)

    s = sub.add_parser("repos", help="repos with uncommitted/unpushed work")
    s.add_argument("--fetch", action="store_true", help="git fetch first (slower)")
    s.add_argument("--all", action="store_true", help="show clean repos too")
    s.add_argument("--refresh", action="store_true", help="rescan for repos")
    s.set_defaults(fn=cmd_repos)

    s = sub.add_parser("ports", help="listening TCP ports")
    s.set_defaults(fn=cmd_ports)

    s = sub.add_parser("kill", help="stop what's listening on a port")
    s.add_argument("port", type=int)
    s.add_argument("-y", "--yes", action="store_true")
    s.set_defaults(fn=cmd_kill)

    s = sub.add_parser("env", help="check .env against .env.example")
    s.add_argument("dir", nargs="?", default=".")
    s.set_defaults(fn=cmd_env)

    s = sub.add_parser("clip", help="search clipboard history")
    s.add_argument("query", nargs="?")
    s.add_argument("-n", type=int, default=20, help="how many results")
    s.add_argument("-c", "--copy", type=int, metavar="N", help="copy result N")
    s.set_defaults(fn=cmd_clip)

    s = sub.add_parser("snip", help="list/copy snippets")
    s.add_argument("name", nargs="?")
    s.set_defaults(fn=cmd_snip)

    sub.add_parser("sort", help="run the Downloads sorter (dlsort flags)", add_help=False)
    s = sub.add_parser("run", help="run an alias from config")
    s.add_argument("alias")
    s.add_argument("extra", nargs=argparse.REMAINDER)

    s = sub.add_parser("config", help="open the config file")
    s.set_defaults(fn=cmd_config)
    return p


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    cfg = load()
    parser = build_parser()

    if argv and argv[0] == "sort":
        from . import dlsort
        dlsort.main(argv[1:])
        return
    if argv and argv[0] == "run":
        if len(argv) < 2:
            parser.parse_args(argv)  # prints usage error
        run_alias(argv[1], argv[2:], cfg)
    if argv and argv[0] not in SUBCOMMANDS and argv[0] in cfg["v"].get("aliases", {}):
        run_alias(argv[0], argv[1:], cfg)

    args = parser.parse_args(argv)
    if not getattr(args, "fn", None):
        parser.print_help()
        return
    try:
        args.fn(args, cfg)
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
