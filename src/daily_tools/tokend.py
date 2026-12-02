"""tokend — menu-bar Claude Code token counter.

Status item: a template SF Symbol gauge (adapts to light/dark menu bars) plus the
token count in the current 5-hour window (or today when idle), in monospaced
digits so it doesn't jitter as it updates. The menu uses right-aligned numbers,
SF Symbols and secondary-colour detail rows. Refreshes every 30s.
"""
from __future__ import annotations

import subprocess
import sys
import time

import rumps
from AppKit import (
    NSApplication,
    NSAttributedString,
    NSColor,
    NSFont,
    NSFontAttributeName,
    NSFontWeightMedium,
    NSFontWeightRegular,
    NSForegroundColorAttributeName,
    NSImage,
    NSImageLeading,
    NSImageSymbolConfiguration,
    NSMutableParagraphStyle,
    NSParagraphStyleAttributeName,
    NSTextAlignmentRight,
    NSTextTab,
)

from . import tokens as tk

REFRESH_SECONDS = 30
STATUS_SYMBOL = "gauge.with.needle"
VALUE_COLUMN = 220  # points: where right-aligned numbers end in the menu


def _noop(_sender) -> None:
    """Info rows get a callback so they render in normal (not greyed) text."""


def symbol(name: str, size: float, weight=NSFontWeightMedium):
    img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    if img is None:
        return None
    cfg = NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, weight)
    img = img.imageWithSymbolConfiguration_(cfg)
    img.setTemplate_(True)
    return img


def _tabbed() -> NSMutableParagraphStyle:
    style = NSMutableParagraphStyle.alloc().init()
    style.setTabStops_([NSTextTab.alloc().initWithTextAlignment_location_options_(
        NSTextAlignmentRight, VALUE_COLUMN, {})])
    return style


TABBED = _tabbed()


def styled(label: str, value: str | None = None, *, icon: str | None = None,
           secondary: bool = False, small: bool = False, callback=_noop) -> rumps.MenuItem:
    """Menu row with the value right-aligned in a column and monospaced digits."""
    key = label if value is None else f"{label} {value}"  # rumps keys items by title
    item = rumps.MenuItem(key, callback=callback)
    size = NSFont.smallSystemFontSize() if small else NSFont.systemFontSize()
    attrs = {
        NSFontAttributeName: NSFont.monospacedDigitSystemFontOfSize_weight_(size, NSFontWeightRegular),
        NSParagraphStyleAttributeName: TABBED,
    }
    if secondary:
        attrs[NSForegroundColorAttributeName] = NSColor.secondaryLabelColor()
    text = label if value is None else f"{label}\t{value}"
    item._menuitem.setAttributedTitle_(NSAttributedString.alloc().initWithString_attributes_(text, attrs))
    if icon:
        item._menuitem.setImage_(symbol(icon, 13, NSFontWeightRegular))
    return item


class TokenApp(rumps.App):
    def __init__(self) -> None:
        # a space keeps rumps from showing the app name before the styled title is applied
        super().__init__("tokend", title=" ", quit_button=None)
        self.con = tk.connect()
        self.status = ("…", False)
        self.refresh()
        self.timer = rumps.Timer(lambda _t: self.refresh(), REFRESH_SECONDS)
        self.timer.start()
        # the NSStatusItem only exists once the run loop starts; style it right after
        self.boot = rumps.Timer(self._first_paint, 0.1)
        self.boot.start()

    # ------------------------------------------------------------ status item
    def _first_paint(self, timer) -> None:
        if self._paint_status():
            timer.stop()

    def _paint_status(self) -> bool:
        nsapp = getattr(self, "_nsapp", None)
        item = getattr(nsapp, "nsstatusitem", None)
        if item is None:
            return False
        button = item.button()
        if button.image() is None:
            button.setImage_(symbol(STATUS_SYMBOL, 14))
            button.setImagePosition_(NSImageLeading)
        text, idle = self.status
        size = NSFont.menuBarFontOfSize_(0).pointSize()
        attrs = {NSFontAttributeName: NSFont.monospacedDigitSystemFontOfSize_weight_(size, NSFontWeightMedium)}
        if idle:
            attrs[NSForegroundColorAttributeName] = NSColor.secondaryLabelColor()
        button.setAttributedTitle_(NSAttributedString.alloc().initWithString_attributes_(f" {text}", attrs))
        button.setToolTip_("Claude Code tokens — current 5h window" if not idle else "Claude Code tokens — today")
        return True

    # ------------------------------------------------------------ menu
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
        self._paint_status()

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
