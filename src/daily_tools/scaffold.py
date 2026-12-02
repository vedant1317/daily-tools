"""v new — scaffold a project with your conventions baked in.

  react-vite     official create-vite (latest) + CI, .env.example, README
  express-mongo  Express 5 + Mongoose API: env validation at boot, /api/health,
                 central error handler, graceful shutdown, node:test + supertest
  py-cli         uv package with an argparse CLI, logging, pytest + ruff, CI

Framework generators run at creation time, so versions are always current.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .ui import BOLD, DIM, GREEN, RESET, die, tilde

TEMPLATES = ("react-vite", "express-mongo", "py-cli")


def sh(cmd: list[str], cwd: Path | None = None, quiet: bool = False) -> None:
    print(f"{DIM}$ {' '.join(cmd)}{RESET}", file=sys.stderr)
    r = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL,
                       capture_output=quiet, text=True)
    if r.returncode != 0:
        if quiet and r.stderr:
            print(r.stderr, file=sys.stderr)
        die(f"command failed: {' '.join(cmd)}")


def write(root: Path, files: dict[str, str], name: str) -> None:
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content.replace("__NAME__", name).lstrip("\n"))


def ensure_gitignore(root: Path, lines: list[str]) -> None:
    gi = root / ".gitignore"
    existing = gi.read_text().splitlines() if gi.exists() else []
    missing = [l for l in lines if l not in existing]
    if missing:
        gi.write_text("\n".join(existing + ([""] if existing else []) + missing) + "\n")


# ------------------------------------------------------------------ shared bits

def readme(title: str, run: str, extra: str = "") -> str:
    return f"""
# {title}

## Run locally

```bash
{run}
```
{extra}
## Environment

Copy `.env.example` to `.env` and fill it in. Never commit `.env`.
"""


NODE_CI = """
name: CI
on: [push, pull_request]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: lts/*
          cache: npm
      - run: npm ci
      - run: npm run lint --if-present
      - run: npm test --if-present
      - run: npm run build --if-present
"""

PY_CI = """
name: CI
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v6
      - run: uv sync --all-groups
      - run: uv run ruff check .
      - run: uv run pytest -q
"""


# ------------------------------------------------------------------ templates

def new_react_vite(root: Path, name: str, args) -> None:
    template = "react-ts" if args.ts else "react"
    sh(["npm", "create", "vite@latest", root.name, "--yes", "--", "--template", template,
        "--no-interactive"], cwd=root.parent)
    write(root, {
        ".env.example": "# Vite only exposes vars prefixed with VITE_\nVITE_API_URL=http://localhost:4000\n",
        ".github/workflows/ci.yml": NODE_CI,
        "README.md": readme(name, "npm install\nnpm run dev"),
    }, name)
    ensure_gitignore(root, [".env", ".env.local"])
    if not args.no_install:
        sh(["npm", "install"], cwd=root)


EXPRESS_FILES = {
    "src/config.js": """
import 'dotenv/config';

// Fail fast at boot if required env vars are missing.
const required = ['MONGO_URI'];
const missing = required.filter((k) => !process.env[k]);
if (missing.length) {
  console.error(`Missing env vars: ${missing.join(', ')} (see .env.example)`);
  process.exit(1);
}

export const config = {
  port: Number(process.env.PORT) || 4000,
  mongoUri: process.env.MONGO_URI,
  corsOrigin: process.env.CORS_ORIGIN?.split(',') ?? '*',
  env: process.env.NODE_ENV ?? 'development',
};
""",
    "src/app.js": """
import express from 'express';
import cors from 'cors';
import helmet from 'helmet';
import mongoose from 'mongoose';

export function createApp({ corsOrigin = '*' } = {}) {
  const app = express();
  app.use(helmet());
  app.use(cors({ origin: corsOrigin }));
  app.use(express.json({ limit: '100kb' }));

  app.get('/api/health', (_req, res) => {
    res.json({ ok: true, db: mongoose.connection.readyState === 1 ? 'up' : 'down' });
  });

  // routes go here: app.use('/api/things', thingsRouter);

  app.use((_req, res) => res.status(404).json({ error: 'Not found' }));

  // Express 5 forwards rejected promises here automatically.
  app.use((err, _req, res, _next) => {
    const status = err.status ?? 500;
    if (status >= 500) console.error(err);
    res.status(status).json({ error: status >= 500 ? 'Internal server error' : err.message });
  });
  return app;
}
""",
    "src/index.js": """
import mongoose from 'mongoose';
import { config } from './config.js';
import { createApp } from './app.js';

await mongoose.connect(config.mongoUri);
const server = createApp({ corsOrigin: config.corsOrigin }).listen(config.port, () => {
  console.log(`__NAME__ listening on http://localhost:${config.port}`);
});

async function shutdown(signal) {
  console.log(`${signal} received, shutting down`);
  server.close(async () => {
    await mongoose.disconnect();
    process.exit(0);
  });
  setTimeout(() => process.exit(1), 10_000).unref();
}
process.on('SIGINT', shutdown);
process.on('SIGTERM', shutdown);
""",
    "test/health.test.js": """
import { test } from 'node:test';
import assert from 'node:assert/strict';
import request from 'supertest';
import { createApp } from '../src/app.js';

test('GET /api/health responds', async () => {
  const res = await request(createApp()).get('/api/health');
  assert.equal(res.status, 200);
  assert.equal(res.body.ok, true);
});

test('unknown route is a JSON 404', async () => {
  const res = await request(createApp()).get('/nope');
  assert.equal(res.status, 404);
  assert.equal(res.body.error, 'Not found');
});
""",
    ".env.example": """
PORT=4000
MONGO_URI=mongodb://localhost:27017/__NAME__
# comma-separated, e.g. http://localhost:5173,https://your-site.vercel.app
CORS_ORIGIN=http://localhost:5173
""",
    ".github/workflows/ci.yml": NODE_CI,
}


def new_express_mongo(root: Path, name: str, args) -> None:
    root.mkdir(parents=True)
    pkg = {
        "name": name,
        "version": "0.1.0",
        "private": True,
        "type": "module",
        "engines": {"node": ">=20"},
        "scripts": {
            "dev": "node --watch src/index.js",
            "start": "node src/index.js",
            "test": "node --test",
        },
    }
    (root / "package.json").write_text(json.dumps(pkg, indent=2) + "\n")
    write(root, EXPRESS_FILES, name)
    write(root, {"README.md": readme(name, "cp .env.example .env\nnpm install\nnpm run dev",
                                     "\nHealth check: `GET /api/health`\n")}, name)
    ensure_gitignore(root, ["node_modules/", ".env", "coverage/", ".DS_Store"])
    if not args.no_install:
        sh(["npm", "install", "express", "mongoose", "dotenv", "cors", "helmet"], cwd=root)
        sh(["npm", "install", "--save-dev", "supertest"], cwd=root)


def new_py_cli(root: Path, name: str, args) -> None:
    pkg = re.sub(r"[^a-z0-9_]", "_", name.lower())
    sh(["uv", "init", "--package", "--name", name, "--no-workspace", str(root)], quiet=True)
    write(root, {
        f"src/{pkg}/__init__.py": """
from .cli import main

__all__ = ["main"]
""",
        f"src/{pkg}/cli.py": '''
"""__NAME__ command-line interface."""
from __future__ import annotations

import argparse
import logging
import sys

log = logging.getLogger("__NAME__")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="__NAME__", description=__doc__)
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    p.add_argument("name", nargs="?", default="world")
    return p


def run(name: str) -> str:
    return f"hello, {name}"


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")
    log.debug("args: %s", args)
    print(run(args.name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
''',
        "tests/test_cli.py": f"""
from {pkg}.cli import main, run


def test_run():
    assert run("x") == "hello, x"


def test_main(capsys):
    assert main(["vedant"]) == 0
    assert "hello, vedant" in capsys.readouterr().out
""",
        ".github/workflows/ci.yml": PY_CI,
        "README.md": readme(name, f"uv sync\nuv run {name} --help\nuv run pytest"),
    }, name)
    # entry point -> cli.main
    pp = root / "pyproject.toml"
    pp.write_text(re.sub(rf'^{re.escape(name)} = ".*"$', f'{name} = "{pkg}.cli:main"',
                         pp.read_text(), flags=re.M))
    ensure_gitignore(root, [".env", ".venv/", "__pycache__/", ".pytest_cache/", ".ruff_cache/"])
    if not args.no_install:
        sh(["uv", "add", "--dev", "pytest", "ruff"], cwd=root, quiet=True)


BUILDERS = {"react-vite": new_react_vite, "express-mongo": new_express_mongo, "py-cli": new_py_cli}


def cmd_new(args, cfg) -> None:
    if not args.template:
        print(__doc__)
        return
    if args.template not in BUILDERS:
        die(f"unknown template '{args.template}' (have: {', '.join(TEMPLATES)})")
    if not args.name:
        die("usage: v new TEMPLATE NAME")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", args.name):
        die("name must be lowercase letters, digits, '-', '_' or '.'")
    root = (Path(args.dir).expanduser() / args.name).resolve()
    if root.exists():
        die(f"{tilde(root)} already exists")
    for tool in ("git", "npm" if args.template != "py-cli" else "uv"):
        if not shutil.which(tool):
            die(f"{tool} is not installed")

    BUILDERS[args.template](root, args.name, args)
    if not (root / ".git").exists():
        subprocess.run(["git", "init", "-q"], cwd=root)

    print(f"\n{GREEN}created{RESET} {BOLD}{args.name}{RESET} {DIM}({args.template}){RESET} at {tilde(root)}")
    print(f"{DIM}git initialised, nothing committed yet{RESET}")
    if args.open:
        editor = cfg["v"]["editor"]
        subprocess.run([editor, str(root)] if shutil.which(editor) else ["open", str(root)])


def register(sub) -> None:
    s = sub.add_parser("new", help="scaffold a project from a template")
    s.add_argument("template", nargs="?", help=", ".join(TEMPLATES))
    s.add_argument("name", nargs="?")
    s.add_argument("--dir", default=".", help="parent folder (default: current)")
    s.add_argument("--ts", action="store_true", help="react-vite: TypeScript")
    s.add_argument("--no-install", action="store_true", help="skip dependency install")
    s.add_argument("--open", action="store_true", help="open in your editor afterwards")
    s.set_defaults(fn=cmd_new)
