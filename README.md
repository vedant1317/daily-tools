# daily-tools

Three personal macOS tools. Python 3.12 stdlib (+ `rumps` for the menu bar), local SQLite/JSON,
no network, no AI.

| Tool | What it does |
|---|---|
| `v` | launcher CLI: open repos, repo status, ports, kill port, `.env` check, aliases |
| `clipd` | 📋 menu-bar clipboard history + snippets (starts at login) |
| `dlsort` | sorts `~/Downloads` into category folders, archives old files, renames screenshots |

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
