"""Adw.Application bootstrap and liquid-glass CSS styling for FLiNG Launcher."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, Gtk

from .. import APP_ID
from .window import MainWindow

APP_CSS = """
/* Single solid colour app background */
window.fling-window,
window.fling-window.background,
window.fling-window.csd,
window.fling-window.solid-csd {
    background-color: @window_bg_color;
    background-image: none;
}

.fling-shell,
paned.fling-paned {
    background-color: @window_bg_color;
    background-image: none;
}

/* Completely invisible fixed-gap drag handle between Pairings and Launcher cards (no white lines) */
paned.fling-paned > separator,
paned.fling-paned > separator.wide,
paned.fling-paned > separator:hover,
paned.fling-paned > separator.wide:hover,
paned.fling-paned > separator:active,
paned.fling-paned > separator.wide:active,
paned.fling-paned > separator:backdrop,
paned.fling-paned > separator.wide:backdrop {
    min-width: 10px;
    min-height: 10px;
    background-color: transparent;
    background-image: none;
    border: none;
    box-shadow: none;
    outline: none;
    margin: 0;
    padding: 0;
}

/* Standalone floating Liquid Glass card for Pairings */
.pairings-glass-card {
    border-radius: 20px;
    background-color: alpha(@card_bg_color, 0.56);
    background-image: linear-gradient(
        155deg,
        alpha(white, 0.20) 0%,
        alpha(white, 0.06) 30%,
        alpha(@card_bg_color, 0.42) 65%,
        alpha(@card_bg_color, 0.60) 100%
    );
    border: 1px solid alpha(white, 0.24);
    box-shadow:
        0 10px 26px alpha(black, 0.22),
        inset 0 1px 1px alpha(white, 0.40),
        inset 0 -1px 0 alpha(black, 0.14);
}

.pairings-card-header {
    padding: 14px 14px 8px 16px;
}

.pairings-card-title {
    font-size: 17px;
    font-weight: 800;
    letter-spacing: -0.2px;
}

.pairings-search {
    border-radius: 999px;
    background-color: alpha(white, 0.10);
    border: 1px solid alpha(white, 0.16);
    box-shadow: inset 0 1px 0 alpha(white, 0.14);
    min-height: 34px;
}

.pairings-search:focus-within {
    background-color: alpha(white, 0.15);
    border-color: alpha(@accent_color, 0.70);
}

.pairings-list {
    background-color: transparent;
}

.pairings-list row {
    border-radius: 14px;
    margin: 2px 4px;
    padding: 2px 4px;
    transition: background-color 140ms ease, border-color 140ms ease;
    border: 1px solid transparent;
}

.pairings-list row:hover {
    background-color: alpha(white, 0.12);
    border-color: alpha(white, 0.16);
}

.pairings-list row:selected {
    background-color: alpha(@accent_bg_color, 0.28);
    background-image: linear-gradient(
        180deg,
        alpha(white, 0.16) 0%,
        alpha(@accent_bg_color, 0.24) 100%
    );
    border-color: alpha(white, 0.28);
    box-shadow:
        0 4px 12px alpha(black, 0.14),
        inset 0 1px 0 alpha(white, 0.28);
}

/* Main launcher workspace card */
.workspace-card {
    border-radius: 20px;
    background-color: @view_bg_color;
    background-image: none;
    border: 1px solid alpha(white, 0.12);
    box-shadow: 0 8px 22px alpha(black, 0.18);
}

.workspace-header {
    padding: 14px 18px 10px 20px;
    border-bottom: 1px solid alpha(currentColor, 0.08);
}

.workspace-title {
    font-size: 16px;
    font-weight: 800;
}

.glass-icon-btn {
    border-radius: 999px;
    min-width: 32px;
    min-height: 32px;
    padding: 0;
    background-color: alpha(white, 0.12);
    border: 1px solid alpha(white, 0.20);
    box-shadow: inset 0 1px 0 alpha(white, 0.24);
}

.glass-icon-btn:hover {
    background-color: alpha(white, 0.20);
}

.glass-pill-btn {
    border-radius: 999px;
    background-color: alpha(white, 0.08);
    border: 1px solid alpha(white, 0.16);
}

.glass-pill-btn:hover {
    background-color: alpha(white, 0.15);
}

.workspace-card list.boxed-list {
    border-radius: 14px;
    background-color: @card_bg_color;
}

.pill-badge {
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 700;
    background-color: alpha(currentColor, 0.12);
}

.accent-badge {
    background-color: alpha(@accent_bg_color, 0.22);
    color: @accent_color;
}

.match-badge {
    background-color: alpha(@success_bg_color, 0.22);
    color: @success_color;
}

.warn-badge {
    background-color: alpha(@warning_bg_color, 0.22);
    color: @warning_color;
}

.launch-bar {
    padding: 10px 16px;
    border-top: 1px solid alpha(currentColor, 0.08);
    background-color: transparent;
    border-bottom-left-radius: 20px;
    border-bottom-right-radius: 20px;
}
"""


class FlingLauncherApp(Adw.Application):
    """GTK4 / Libadwaita application."""

    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self._window: MainWindow | None = None

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_string(APP_CSS)
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1
            )

    def do_activate(self) -> None:
        if self._window is None:
            self._window = MainWindow(self)
        self._window.present()


def run_gui(argv: list[str] | None = None) -> int:
    app = FlingLauncherApp()
    return app.run(argv)
