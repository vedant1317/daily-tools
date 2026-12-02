"""tokend — menu-bar Claude Code token counter.

Status item: a template SF Symbol gauge plus the token count in the current
5-hour window (or today, dimmed, when idle) in monospaced digits. The menu
breaks it down by period, model, project and day. Refreshes every 30s.
"""
from __future__ import annotations

import subprocess
import sys
import time

import rumps
from AppKit import NSApplication

from . import tokens as tk
from .menubar import paint_status, paint_when_ready, styled

REFRESH_SECONDS = 30
STATUS_SYMBOL = "gauge.with.needle"


class TokenApp(rumps.App):
    def __init__(self) -> None:
        # a space keeps rumps from showing the app name before the styled title is applied
        super().__init__("tokend", title=" ", quit_button=None)
        self.con = tk.connect()
        self.status = ("…", False)
        self.refresh()
        self.timer = rumps.Timer(lambda _t: self.refresh(), REFRESH_SECONDS)
        self.timer.start()
        self.boot = paint_when_ready(self, self._paint)

    def _paint(self) -> bool:
        text, idle = self.status
        return paint_status(self, icon=STATUS_SYMBOL, text=text, dim=idle,
                            tooltip="Claude Code tokens — today" if idle
                            else "Claude Code tokens — current 5-hour window")

    def breakdown(self, label: str, t: dict, icon: str) -> rumps.MenuItem:
        item = styled(label, tk.fmt(t["fresh"]), icon=icon)
        for name, key in (("Input", "input"), ("Output", "output"),
                          ("Cache write", "cache_write"), ("Cache read", "cache_read")):
            item.add(styled(name, tk.fmt(t[key])))
        item.add(rumps.separator)
        item.add(styled("Responses", f"{t['responses']:,}", secondary=True))
        return item

    def refresh(self) -> None:
        try:
            tk.index(self.con)
        except Exception as e:  # never let a bad transcript line kill the menu bar app
            print(f"index error: {e}", file=sys.stderr, flush=True)
        con = self.con
        blk = tk.current_block(con)
        today = tk.totals(con, tk.start_of_day())
        items: list = []

        if blk:
            t5 = tk.totals(con, blk[0])
            left = int(blk[1] - time.time())
            self.status = (tk.fmt(t5["fresh"]), False)
            items.append(self.breakdown("5-hour window", t5, "clock"))
            items.append(styled(f"Resets in {left // 3600}h {left % 3600 // 60:02d}m",
                                secondary=True, small=True))
        else:
            self.status = (tk.fmt(today["fresh"]), True)
            items.append(styled("5-hour window", "idle", icon="clock", secondary=True))
        items.append(rumps.separator)
        items.append(self.breakdown("Today", today, "sun.max"))
        items.append(self.breakdown("Last 7 days", tk.totals(con, tk.start_of_day(6)), "calendar"))
        items.append(self.breakdown("This month", tk.totals(con, tk.start_of_month()), "calendar.badge.clock"))
        items.append(self.breakdown("All time", tk.totals(con, 0), "infinity"))
        items.append(rumps.separator)

        models = styled("By model", icon="cpu")
        for k, t in tk.grouped(con, "model", tk.start_of_day()):
            models.add(styled(tk.short_model(k), tk.fmt(t["fresh"])))
        if not models.keys():
            models.add(styled("Nothing yet today", secondary=True))
        models.add(rumps.separator)
        models.add(styled("Today", secondary=True, small=True))
        items.append(models)

        projects = styled("By project", icon="folder")
        for k, t in tk.grouped(con, "project", tk.start_of_day(6)):
            projects.add(styled(k, tk.fmt(t["fresh"])))
        if not projects.keys():
            projects.add(styled("Nothing yet", secondary=True))
        projects.add(rumps.separator)
        projects.add(styled("Last 7 days", secondary=True, small=True))
        items.append(projects)

        days = styled("By day", icon="chart.bar.xaxis")
        for d in range(6, -1, -1):
            t = tk.totals(con, tk.start_of_day(d), tk.start_of_day(d - 1) if d else None)
            label = time.strftime("%a %d %b", time.localtime(tk.start_of_day(d)))
            days.add(styled(label, tk.fmt(t["fresh"])))
        items.append(days)

        items.append(rumps.separator)
        items.append(styled("Refresh", icon="arrow.clockwise", callback=lambda _s: self.refresh()))
        items.append(styled("Full report in Terminal", icon="terminal", callback=self.open_report))
        items.append(rumps.separator)
        items.append(styled("Excludes cache reads", secondary=True, small=True))
        items.append(styled("Quit", icon="power", callback=rumps.quit_application))

        self.menu.clear()
        self.menu.update(items)
        self._paint()

    def open_report(self, _sender) -> None:
        script = 'tell application "Terminal" to do script "v tokens"\ntell application "Terminal" to activate'
        subprocess.Popen(["osascript", "-e", script])


def main() -> None:
    app = TokenApp()
    NSApplication.sharedApplication().setActivationPolicy_(1)  # menu bar only, no Dock icon
    print("tokend running", file=sys.stderr, flush=True)
    app.run()


if __name__ == "__main__":
    main()
