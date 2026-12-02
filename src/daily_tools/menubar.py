"""Shared native styling for the rumps menu-bar apps (clipd, tokend).

- status items use template SF Symbols, so they follow the light/dark menu bar
- menu rows get monospaced digits, a right-aligned value column, optional SF
  Symbol icons and secondary-colour text
"""
from __future__ import annotations

import rumps
from AppKit import (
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
    NSMutableAttributedString,
    NSMutableParagraphStyle,
    NSParagraphStyleAttributeName,
    NSTextAlignmentRight,
    NSTextTab,
)
from Foundation import NSMakeRange

DEFAULT_COLUMN = 220  # points: where right-aligned values end


def noop(_sender) -> None:
    """Info rows get a callback so they render in normal (not greyed) text."""


def symbol(name: str, size: float, weight=NSFontWeightMedium):
    img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    if img is None:
        return None
    cfg = NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, weight)
    img = img.imageWithSymbolConfiguration_(cfg)
    img.setTemplate_(True)
    return img


_TAB_STYLES: dict[int, NSMutableParagraphStyle] = {}


def _tabbed(column: int) -> NSMutableParagraphStyle:
    if column not in _TAB_STYLES:
        style = NSMutableParagraphStyle.alloc().init()
        style.setTabStops_([NSTextTab.alloc().initWithTextAlignment_location_options_(
            NSTextAlignmentRight, column, {})])
        _TAB_STYLES[column] = style
    return _TAB_STYLES[column]


def styled(label: str, value: str | None = None, *, icon: str | None = None,
           secondary: bool = False, small: bool = False, value_secondary: bool = False,
           callback=noop, key: str | None = None, shortcut: str | None = None,
           column: int = DEFAULT_COLUMN) -> rumps.MenuItem:
    """A menu row: `label`, then `value` right-aligned at `column`.

    rumps keys items by title, so pass a unique `key` when labels can repeat."""
    item = rumps.MenuItem(key or (label if value is None else f"{label} {value}"),
                          callback=callback, key=shortcut)
    size = NSFont.smallSystemFontSize() if small else NSFont.systemFontSize()
    base = {
        NSFontAttributeName: NSFont.monospacedDigitSystemFontOfSize_weight_(size, NSFontWeightRegular),
        NSParagraphStyleAttributeName: _tabbed(column),
        NSForegroundColorAttributeName: NSColor.secondaryLabelColor() if secondary else NSColor.labelColor(),
    }
    text = label if value is None else f"{label}\t{value}"
    s = NSMutableAttributedString.alloc().initWithString_attributes_(text, base)
    if value is not None and value_secondary:
        s.addAttribute_value_range_(NSForegroundColorAttributeName, NSColor.secondaryLabelColor(),
                                    NSMakeRange(len(label) + 1, len(value)))
    item._menuitem.setAttributedTitle_(s)
    if icon:
        item._menuitem.setImage_(symbol(icon, 13, NSFontWeightRegular))
    return item


def paint_status(app: rumps.App, *, icon: str, text: str = "", dim: bool = False,
                 tooltip: str | None = None, icon_size: float = 14) -> bool:
    """Style the app's NSStatusItem. Returns False until rumps has created it
    (it only exists once the run loop has started)."""
    item = getattr(getattr(app, "_nsapp", None), "nsstatusitem", None)
    if item is None:
        return False
    button = item.button()
    if getattr(app, "_painted_icon", None) != icon:
        button.setImage_(symbol(icon, icon_size))
        button.setImagePosition_(NSImageLeading)
        app._painted_icon = icon
    if text:
        size = NSFont.menuBarFontOfSize_(0).pointSize()
        attrs = {NSFontAttributeName: NSFont.monospacedDigitSystemFontOfSize_weight_(size, NSFontWeightMedium)}
        if dim:
            attrs[NSForegroundColorAttributeName] = NSColor.secondaryLabelColor()
        button.setAttributedTitle_(NSAttributedString.alloc().initWithString_attributes_(f" {text}", attrs))
    else:
        button.setTitle_("")
    button.setAppearsDisabled_(dim and not text)  # icon-only items dim the glyph itself
    if tooltip:
        button.setToolTip_(tooltip)
    return True


def paint_when_ready(app: rumps.App, paint) -> rumps.Timer:
    """Run `paint()` as soon as the status item exists (polls every 0.1s, then stops)."""
    def tick(timer):
        if paint():
            timer.stop()
    t = rumps.Timer(tick, 0.1)
    t.start()
    return t
