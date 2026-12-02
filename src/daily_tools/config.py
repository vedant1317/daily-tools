"""Shared config + paths. Config lives in ~/.config/daily-tools/config.toml."""
from __future__ import annotations

import tomllib
from pathlib import Path

HOME = Path.home()
CONFIG_DIR = HOME / ".config" / "daily-tools"
CONFIG_PATH = CONFIG_DIR / "config.toml"
DATA_DIR = HOME / ".local" / "share" / "daily-tools"
LOG_DIR = HOME / "Library" / "Logs" / "daily-tools"

DEFAULT_CONFIG = """\
# daily-tools config. Edit with: v config

[v]
editor = "cursor"                       # command used by `v proj` to open a repo
project_roots = ["~", "~/Developer"]    # where to look for git repos
scan_depth = 3
ignore = ["Library", "Applications", "Downloads", "Music", "Movies", "Pictures",
          "Public", "node_modules", "venv", ".venv"]

# `v <alias>` or `v run <alias>` runs the command in the current directory.
[v.aliases]
deploy = "git push origin main"
dev = "npm run dev"
build = "npm run build"

[clip]
max_items = 500        # history size kept in SQLite
menu_items = 15        # shown at the top of the menu (⌘1–⌘9 for the first nine)
more_items = 35        # shown in the "More" submenu
poll_seconds = 0.5

# Shown in the menu-bar "Snippets" submenu; `v snip <name>` copies one.
[clip.snippets]
gh = "https://github.com/"
sig = "Thanks,\\nVedant"

[dlsort]
folder = "~/Downloads"
min_age_minutes = 10       # leave fresh downloads alone so the browser can still open them
archive_after_days = 30    # sorted files older than this go to _Archive/YYYY-MM/<Category>/
rename_screenshots = true  # "Screenshot 2026-11-28 at 3.13.36 PM.png" -> "2026-11-28_151336.png"

[dlsort.categories]
Documents = ["pdf", "doc", "docx", "txt", "rtf", "odt", "pages", "md", "tex", "epub"]
Spreadsheets = ["xls", "xlsx", "csv", "numbers"]
Slides = ["ppt", "pptx", "key"]
Images = ["jpg", "jpeg", "png", "gif", "heic", "webp", "svg", "bmp", "tiff"]
Videos = ["mp4", "mov", "mkv", "avi", "webm"]
Audio = ["mp3", "wav", "m4a", "flac", "aac", "ogg"]
Archives = ["zip", "rar", "7z", "tar", "gz", "tgz", "bz2"]
Installers = ["dmg", "pkg", "exe", "msi"]
Code = ["py", "js", "ts", "jsx", "tsx", "cpp", "c", "h", "java", "html", "css", "json",
        "sh", "ipynb", "env", "yml", "yaml", "sql"]
"""


def expand(p: str) -> Path:
    return Path(p).expanduser()


def load() -> dict:
    """Load config, writing the default file on first use.

    Each section is shallow-merged over the defaults, so a missing scalar falls
    back to its default but user-owned tables (aliases, snippets, categories)
    replace the default table entirely.
    """
    if not CONFIG_PATH.exists():
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(DEFAULT_CONFIG)
    with CONFIG_PATH.open("rb") as f:
        user = tomllib.load(f)
    merged = tomllib.loads(DEFAULT_CONFIG)
    for section, values in user.items():
        if isinstance(values, dict) and isinstance(merged.get(section), dict):
            merged[section] = {**merged[section], **values}
        else:
            merged[section] = values
    return merged
