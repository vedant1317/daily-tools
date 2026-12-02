"""Small terminal helpers shared by v subcommands."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from .config import HOME

_TTY = sys.stdout.isatty()
BOLD, DIM, RED, GREEN, YELLOW, RESET = (
    ("\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[33m", "\033[0m") if _TTY else ("",) * 6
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


def human(n_bytes: float) -> str:
    for unit in ("B", "K", "M", "G", "T"):
        if n_bytes < 1024 or unit == "T":
            return f"{n_bytes:.0f}{unit}" if unit in ("B", "K") else f"{n_bytes:.1f}{unit}"
        n_bytes /= 1024
    return f"{n_bytes:.1f}T"


def parse_selection(text: str, n: int) -> list[int]:
    """'1,3-5' -> [0, 2, 3, 4] (0-based). Raises ValueError on bad input."""
    picked: set[int] = set()
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            a, b = (int(x) for x in part.split("-", 1))
            rng = range(a, b + 1)
        else:
            rng = range(int(part), int(part) + 1)
        for i in rng:
            if not 1 <= i <= n:
                raise ValueError(f"{i} is out of range 1-{n}")
            picked.add(i - 1)
    return sorted(picked)
