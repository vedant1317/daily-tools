# daily-tools

Three personal macOS tools. Python 3.12 stdlib (+ `rumps` for the menu bar), local SQLite/JSON,
no network, no AI.

| Tool | What it does |
|---|---|
| `v` | launcher CLI: open repos, repo status, ports, kill port, `.env` check, aliases |
| `clipd` | 📋 menu-bar clipboard history + snippets (starts at login) |
| `dlsort` | sorts `~/Downloads` into category folders, archives old files, renames screenshots |
| `tokend` | 📊 menu-bar Claude Code token counter (starts at login); `v tokens` for the full report |

## Install

```bash
./install.sh                   # CLI tools + clipd at login
./install.sh --enable-sorter   # also run dlsort every 5 min
./install.sh --disable-sorter
./install.sh --uninstall
```

Code is installed editable (`uv tool install -e`), so edits to `src/` take effect immediately.
Restart clipd after editing it: `launchctl kickstart -k gui/$(id -u)/local.daily-tools.clipd`.

Config: `~/.config/daily-tools/config.toml` (`v config` opens it).
Data: `~/.local/share/daily-tools/` · Logs: `~/Library/Logs/daily-tools/`

## v

```
v p port            open "vedant walunj portfolio" in Cursor (fuzzy; picks if ambiguous)
v p                 list all repos found under ~ and ~/Developer
v repos [--fetch]   repos with changes / unpushed commits / behind remote
v ports             listening ports + which project folder started them
v kill 5173         stop whatever holds :5173 (asks first; -y to skip)
v env               .env vs .env.example: missing/extra/empty keys, gitignored?, committed?
v clip [query] [-c N]   search clipboard history, copy result N
v snip [name]       list snippets / copy one
v sort -n           dlsort dry run
v deploy            any alias from [v.aliases] runs in the current dir
```

### Dev-machine commands

```
v clean -n                     list regenerable junk + sizes (node_modules, .venv, .next, caches)
v clean                        same, then pick: 1,3-5 · idle · all (asks before deleting)
v clean --select idle -y       non-interactive: projects untouched ≥60 days (--idle N)

v new react-vite my-app [--ts] official create-vite + CI, .env.example, README
v new express-mongo my-api     Express 5 + Mongoose, env check at boot, /api/health, tests
v new py-cli my-tool           uv package, argparse CLI, pytest + ruff, CI
                               (--dir PARENT, --no-install, --open)

v week                         your commits across all repos, last 7 days
v week --days 14 | --since 2026-11-01 | --copy (markdown to clipboard) | --md

v mongo status                 service, version, port, data size
v mongo start | stop | restart
v mongo ls                     databases + sizes
v mongo dump DB                → ~/Backups/mongo/DB-YYYYmmdd-HHMM.archive.gz
v mongo restore FILE [--to DB] [--drop]   asks first
                               (--uri or $MONGO_URI for Atlas/another server; passwords are masked)

v setup export                 → ~/Developer/dotfiles: Brewfile (incl. npm globals), dotfiles with
                               secrets redacted, bootstrap.sh for a new Mac (--to DIR)
```

`v clean` only flags `.venv`/`venv`/`env` that contain `pyvenv.cfg`, and `dist`/`build`/`out`/`target`
only when they're gitignored inside a repo. It never deletes outside your home folder.

`cd` into a repo (add to `~/.zshrc`):

```bash
vcd() { local d; d="$(v proj --path "$@")" && cd "$d"; }
```

## clipd

- Text clips only; max 500 kept (config). ⌘1–⌘9 pick while the menu is open.
- Skips anything a password manager marks as concealed/transient (nspasteboard.org types).
- **Pause recording** before copying something sensitive from an app that doesn't mark it.
- Snippets are copy-on-click (no typed text expansion: that needs Accessibility access).

## dlsort

- Loose files older than 10 min → `Documents/`, `Images/`, `Code/`, … (`Other/` for unknown types).
- Sorted files older than 30 days → `_Archive/YYYY-MM/<Category>/`.
- Never touches folders, hidden files, or `.crdownload/.part/.download` files.
- Every move is journaled: `dlsort --undo` reverts the last run.

**Permissions:** `~/Downloads` is privacy-protected. Running `dlsort` from your terminal works because
the terminal has access. The launchd agent runs python directly, so if
`~/Library/Logs/daily-tools/local.daily-tools.dlsort.log` shows "permission denied", add
`~/.local/share/uv/python/cpython-3.12-macos-aarch64-none/bin/python3.12` to
System Settings → Privacy & Security → Full Disk Access (or Files & Folders → Downloads if offered).

## tokend / v tokens

Reads the transcripts Claude Code writes to `~/.claude/projects` (CLI, desktop Code tab, subagents)
and keeps a de-duplicated index in `~/.local/share/daily-tools/tokens.db`. Only new bytes are parsed
on each refresh (every 30s).

- Menu-bar title: tokens in the current **5-hour window** (Claude plans meter usage per 5h session),
  or today's total when idle.
- Menu: 5h window (with reset time), today, last 7 days, this month (each with an input / output /
  cache write / cache read breakdown), plus by model, by project (git repo root) and by day.
- `v tokens [--days N]`: the same report in the terminal, with a per-day bar chart.

Headline numbers are input + output + cache writes. Cache reads (re-reading context already in the
cache) are shown separately because they dwarf everything else. claude.ai chats are not logged
locally, so they are not counted.
