"""v mongo — local MongoDB helper.

  v mongo status          service state, version, port, data size
  v mongo start | stop    brew services start/stop mongodb-community
  v mongo ls              databases with sizes
  v mongo dump DB         back up DB to ~/Backups/mongo/DB-YYYYmmdd-HHMM.archive.gz
  v mongo restore FILE    restore a dump (asks first; --drop replaces existing data)

Defaults to mongodb://localhost:27017. Use --uri or $MONGO_URI for another server.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from .config import HOME
from .ui import BOLD, DIM, GREEN, RED, RESET, YELLOW, confirm, die, human, tilde

DEFAULT_URI = "mongodb://localhost:27017"
BACKUP_DIR = HOME / "Backups" / "mongo"
FORMULA = "mongodb-community"


def redact(uri: str) -> str:
    return re.sub(r"//([^:/@]+):([^@]+)@", r"//\1:****@", uri)


def need(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        pkg = "mongosh" if tool == "mongosh" else "mongodb-database-tools"
        die(f"{tool} not found (brew install {pkg})")
    return path


def db_from_archive(src: Path) -> str:
    """'my-db-20261202-0601.archive.gz' -> 'my-db' (the name v mongo dump wrote)."""
    m = re.match(r"(.+)-\d{8}-\d{4}\.archive\.gz$", src.name)
    if not m:
        die("can't tell the source database from the file name; restore without --to")
    return m.group(1)


def mongosh_json(uri: str, js: str) -> object:
    r = subprocess.run([need("mongosh"), uri, "--quiet", "--eval", f"JSON.stringify({js})"],
                       capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        msg = (r.stderr or r.stdout).strip().splitlines()
        die(f"can't reach {redact(uri)}: {msg[-1] if msg else 'mongosh failed'}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def port_open(host: str = "127.0.0.1", port: int = 27017) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def brew_service_state() -> str:
    r = subprocess.run(["brew", "services", "info", FORMULA, "--json"], capture_output=True, text=True)
    try:
        info = json.loads(r.stdout)[0]
        return "running" if info.get("running") else info.get("status") or "stopped"
    except (ValueError, IndexError, KeyError):
        return "unknown"


def dbpath() -> Path:
    conf = Path("/opt/homebrew/etc/mongod.conf")
    if conf.exists():
        m = re.search(r"dbPath:\s*(\S+)", conf.read_text())
        if m:
            return Path(m.group(1))
    return Path("/opt/homebrew/var/mongodb")


def du(path: Path) -> int:
    r = subprocess.run(["du", "-sk", str(path)], capture_output=True, text=True)
    return int(r.stdout.split()[0]) * 1024 if r.stdout else 0


def cmd_status(args) -> None:
    ver = subprocess.run(["mongod", "--version"], capture_output=True, text=True).stdout.splitlines()
    print(f"{BOLD}mongod{RESET}   {ver[0].replace('db version ', '') if ver else 'not installed'}")
    state = brew_service_state()
    color = GREEN if state == "running" else YELLOW
    print(f"{BOLD}service{RESET}  {color}{state}{RESET} {DIM}(brew services){RESET}")
    print(f"{BOLD}port{RESET}     27017 {'open' if port_open() else 'closed'}")
    d = dbpath()
    if d.exists():
        print(f"{BOLD}data{RESET}     {tilde(d)} {DIM}{human(du(d))}{RESET}")
    log = Path("/opt/homebrew/var/log/mongodb/mongo.log")
    if state not in ("running", "none", "stopped", "unknown") and log.exists():
        print(f"{RED}last log lines:{RESET}")
        subprocess.run(["tail", "-5", str(log)])


def cmd_service(action: str) -> None:
    r = subprocess.run(["brew", "services", action, FORMULA], text=True)
    if r.returncode:
        sys.exit(r.returncode)
    if action == "start":
        import time
        for _ in range(30):
            if port_open():
                print(f"{GREEN}mongod is accepting connections on :27017{RESET}")
                return
            time.sleep(0.5)
        print(f"{RED}mongod didn't open :27017 within 15s{RESET} — "
              f"check /opt/homebrew/var/log/mongodb/mongo.log (after a major upgrade, "
              f"look for 'featureCompatibilityVersion')")
        sys.exit(1)


def cmd_ls(args) -> None:
    # sizeOnDisk comes back as a Long; convert in mongosh so JSON gets plain numbers
    res = mongosh_json(args.uri, "db.adminCommand({listDatabases: 1}).databases"
                                 ".map(d => ({name: d.name, size: Number(d.sizeOnDisk)}))")
    dbs = sorted(res, key=lambda d: -d["size"])
    for d in dbs:
        sys_db = d["name"] in ("admin", "config", "local")
        print(f"  {human(d['size']):>7}  {DIM if sys_db else BOLD}{d['name']}{RESET}")
    print(f"{DIM}{len(dbs)} databases on {redact(args.uri)}{RESET}")


def cmd_dump(args) -> None:
    if not args.db:
        die("usage: v mongo dump DB")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    out = Path(args.out).expanduser() if args.out else \
        BACKUP_DIR / f"{args.db}-{datetime.now():%Y%m%d-%H%M}.archive.gz"
    r = subprocess.run([need("mongodump"), f"--uri={args.uri}", f"--db={args.db}",
                        f"--archive={out}", "--gzip", "--quiet"])
    if r.returncode:
        die("mongodump failed")
    print(f"{GREEN}backed up {args.db}{RESET} → {tilde(out)} {DIM}({human(out.stat().st_size)}){RESET}")


def cmd_restore(args) -> None:
    if not args.db:
        die("usage: v mongo restore FILE [--to DB] [--drop]")
    src = Path(args.db).expanduser()
    if not src.exists():
        die(f"{src} not found")
    cmd = [need("mongorestore"), f"--uri={args.uri}", f"--archive={src}", "--gzip"]
    if args.to:
        from_db = db_from_archive(src)
        cmd += [f"--nsFrom={from_db}.*", f"--nsTo={args.to}.*"]
    if args.drop:
        cmd.append("--drop")
    target = args.to or "its original database"
    warn = f"{RED}drop and replace{RESET}" if args.drop else "merge into"
    if not args.yes and not confirm(f"{warn} {target} on {redact(args.uri)} from {src.name}?"):
        print("cancelled")
        return
    sys.exit(subprocess.run(cmd).returncode)


def cmd_mongo(args, cfg) -> None:
    action = args.action
    if action in (None, "help"):
        print(__doc__)
    elif action == "status":
        cmd_status(args)
    elif action in ("start", "stop", "restart"):
        cmd_service(action)
    elif action == "ls":
        cmd_ls(args)
    elif action == "dump":
        cmd_dump(args)
    elif action == "restore":
        cmd_restore(args)
    else:
        die(f"unknown action '{action}' (status, start, stop, restart, ls, dump, restore)")


def register(sub) -> None:
    s = sub.add_parser("mongo", help="local MongoDB: status/start/stop/ls/dump/restore")
    s.add_argument("action", nargs="?")
    s.add_argument("db", nargs="?", help="database (dump) or archive file (restore)")
    s.add_argument("--uri", default=os.environ.get("MONGO_URI", DEFAULT_URI))
    s.add_argument("--out", help="dump: output file")
    s.add_argument("--to", help="restore: into this database name")
    s.add_argument("--drop", action="store_true", help="restore: drop collections first")
    s.add_argument("-y", "--yes", action="store_true")
    s.set_defaults(fn=cmd_mongo)
