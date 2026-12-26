"""Adw.Application bootstrap, theme manager, and Liquid Glass / Breeze CSS styling."""

from __future__ import annotations

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, Gtk

from .. import APP_ID
from ..models import AppSettings, ColorScheme
from ..paths import get_original_gtk_theme, register_original_gtk_theme
from ..store import SettingsStore
from .window import MainWindow

_INITIAL_GTK_THEME = os.environ.get("GTK_THEME", "")


def prepare_gtk_environment() -> str:
    """Capture and clear GTK_THEME for this GUI process before GTK4 initializes.

    Some desktop environments export dark-only GTK_THEME values (e.g. GTK_THEME=*-Dark)
    that override Libadwaita's Adw.StyleManager and leave light-colored text on light
    backgrounds. We preserve the original value via `register_original_gtk_theme()` so
    child processes spawned by the launcher keep the user's untouched environment.
    """
    global _INITIAL_GTK_THEME
    current = os.environ.pop("GTK_THEME", "")
    if current:
        _INITIAL_GTK_THEME = current
        register_original_gtk_theme(current)
    return _INITIAL_GTK_THEME

APP_CSS = """
/* ==========================================================================
   Shared Layout & Typography
   ========================================================================== */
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

.pairings-card-title {
    font-size: 17px;
    font-weight: 800;
    letter-spacing: -0.2px;
}

.workspace-title {
    font-size: 16px;
    font-weight: 800;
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
    border-top: 1px solid alpha(currentColor, 0.10);
    background-color: transparent;
}

.pairings-list {
    background-color: transparent;
}

.settings-segmented {
    padding: 2px;
}

windowcontrols {
    border-spacing: 4px;
}

windowcontrols button {
    min-width: 28px;
    min-height: 28px;
    padding: 0;
}

window.ui-liquid-glass windowcontrols button {
    border-radius: 999px;
}

window.ui-breeze windowcontrols button {
    border-radius: 5px;
}

window.fling-window.scheme-light windowcontrols button {
    color: #0b0e14;
}

window.fling-window.scheme-light windowcontrols button.close:hover,
window.fling-window.scheme-light .window-close-fallback-btn:hover {
    background-color: rgba(192, 28, 40, 0.16);
    color: #b91c1c;
}

window.fling-window.scheme-dark windowcontrols button.close:hover,
window.fling-window.scheme-dark .window-close-fallback-btn:hover {
    background-color: rgba(239, 68, 68, 0.24);
    color: #fecaca;
}

/* ==========================================================================
   Shared Light-Mode High-Contrast Readability Rules (Liquid Glass & Breeze)
   ========================================================================== */
window.fling-window.scheme-light {
    color: #0b0e14;
}

window.fling-window.scheme-light label,
window.fling-window.scheme-light image {
    color: inherit;
}

window.fling-window.scheme-light preferencesgroup,
window.fling-window.scheme-light list.boxed-list,
window.fling-window.scheme-light list.boxed-list > row,
window.fling-window.scheme-light row.action,
window.fling-window.scheme-light row.combo,
window.fling-window.scheme-light row.spin,
window.fling-window.scheme-light row.switch,
window.fling-window.scheme-light row.entry,
window.fling-window.scheme-light row.expander {
    color: #0b0e14;
}

window.fling-window.scheme-light .dimmed,
window.fling-window.scheme-light .dim-label,
window.fling-window.scheme-light .description,
window.fling-window.scheme-light row label.subtitle,
window.fling-window.scheme-light row .subtitle,
window.fling-window.scheme-light row.expander image.expander-row-arrow,
window.fling-window.scheme-light preferencesgroup > box > box > label.dim-label,
window.fling-window.scheme-light preferencesgroup > box > box > label.dimmed,
window.fling-window.scheme-light preferencesgroup > box > box > label.description {
    color: #2c3440;
    opacity: 1;
}

window.fling-window.scheme-light row.combo dropdown button,
window.fling-window.scheme-light row.combo label.subtitle,
window.fling-window.scheme-light row.combo .subtitle {
    color: #0b0e14;
    font-weight: 600;
    opacity: 1;
}

window.fling-window.scheme-light textview,
window.fling-window.scheme-light textview text {
    background-color: #ffffff;
    color: #0b0e14;
}

window.fling-window.scheme-light entry,
window.fling-window.scheme-light searchentry,
window.fling-window.scheme-light spinbutton,
window.fling-window.scheme-light row.entry text {
    color: #0b0e14;
    caret-color: #0b0e14;
}

window.fling-window.scheme-light entry > text > placeholder,
window.fling-window.scheme-light searchentry > text > placeholder,
window.fling-window.scheme-light spinbutton > text > placeholder {
    color: #475569;
    opacity: 1;
}

window.fling-window.scheme-light switch {
    background-color: #cbd5e1;
    border: 1px solid #94a3b8;
}

window.fling-window.scheme-light switch slider {
    background-color: #ffffff;
    border: 1px solid rgba(15, 23, 42, 0.22);
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.18);
}

window.fling-window.scheme-light button.link,
window.fling-window.scheme-light linkbutton {
    color: #1254a8;
}

window.fling-window.scheme-light .pill-badge {
    background-color: rgba(15, 23, 42, 0.08);
    color: #1e293b;
    border: 1px solid rgba(15, 23, 42, 0.14);
}

window.fling-window.scheme-light .accent-badge {
    background-color: rgba(28, 113, 216, 0.14);
    color: #1254a8;
    border: 1px solid rgba(28, 113, 216, 0.34);
}

window.fling-window.scheme-light .match-badge {
    background-color: rgba(22, 163, 74, 0.15);
    color: #146c35;
    border: 1px solid rgba(22, 163, 74, 0.34);
}

window.fling-window.scheme-light .warn-badge {
    background-color: rgba(217, 119, 6, 0.16);
    color: #92400e;
    border: 1px solid rgba(217, 119, 6, 0.36);
}

window.fling-window.scheme-light .error {
    color: #b91c1c;
}

window.fling-window.scheme-light .success {
    color: #15803d;
}

window.fling-window.scheme-light .warning {
    color: #b45309;
}

/* ==========================================================================
   UI Style: Liquid Glass (Dark & Light)
   ========================================================================== */
window.ui-liquid-glass paned.fling-paned > separator,
window.ui-liquid-glass paned.fling-paned > separator.wide,
window.ui-liquid-glass paned.fling-paned > separator:hover,
window.ui-liquid-glass paned.fling-paned > separator.wide:hover,
window.ui-liquid-glass paned.fling-paned > separator:active,
window.ui-liquid-glass paned.fling-paned > separator.wide:active,
window.ui-liquid-glass paned.fling-paned > separator:backdrop,
window.ui-liquid-glass paned.fling-paned > separator.wide:backdrop {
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

window.ui-liquid-glass.scheme-light,
window.ui-liquid-glass.scheme-light.background,
window.ui-liquid-glass.scheme-light.csd,
window.ui-liquid-glass.scheme-light.solid-csd,
window.ui-liquid-glass.scheme-light .fling-shell,
window.ui-liquid-glass.scheme-light paned.fling-paned {
    background-color: #dde3ec;
    color: #161a20;
}

window.ui-liquid-glass .pairings-glass-card {
    border-radius: 20px;
}

window.ui-liquid-glass.scheme-dark .pairings-glass-card {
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

window.ui-liquid-glass.scheme-light .pairings-glass-card {
    background-color: #f4f7fb;
    background-image: linear-gradient(
        155deg,
        rgba(255, 255, 255, 0.96) 0%,
        rgba(245, 248, 253, 0.90) 52%,
        rgba(235, 241, 249, 0.94) 100%
    );
    border: 1px solid rgba(15, 23, 42, 0.15);
    box-shadow:
        0 10px 24px rgba(15, 23, 42, 0.10),
        inset 0 1px 1px rgba(255, 255, 255, 0.98),
        inset 0 -1px 0 rgba(15, 23, 42, 0.06);
    color: #161a20;
}

window.ui-liquid-glass .pairings-card-header {
    padding: 14px 14px 8px 16px;
}

window.ui-liquid-glass .pairings-search {
    border-radius: 999px;
    min-height: 34px;
}

window.ui-liquid-glass.scheme-dark .pairings-search {
    background-color: alpha(white, 0.10);
    border: 1px solid alpha(white, 0.16);
    box-shadow: inset 0 1px 0 alpha(white, 0.14);
}

window.ui-liquid-glass.scheme-light .pairings-search {
    background-color: #ffffff;
    border: 1px solid rgba(15, 23, 42, 0.20);
    box-shadow: inset 0 1px 2px rgba(15, 23, 42, 0.05);
    color: #161a20;
}

window.ui-liquid-glass .pairings-search:focus-within {
    border-color: alpha(@accent_color, 0.72);
}

window.ui-liquid-glass.scheme-light .pairings-search:focus-within {
    border-color: #1c71d8;
}

window.ui-liquid-glass .pairings-list row {
    border-radius: 14px;
    margin: 2px 4px;
    padding: 2px 4px;
    transition: background-color 140ms ease, border-color 140ms ease;
    border: 1px solid transparent;
}

window.ui-liquid-glass.scheme-dark .pairings-list row:hover {
    background-color: alpha(white, 0.12);
    border-color: alpha(white, 0.16);
}

window.ui-liquid-glass.scheme-light .pairings-list row:hover {
    background-color: rgba(15, 23, 42, 0.06);
    border-color: rgba(15, 23, 42, 0.12);
}

window.ui-liquid-glass.scheme-dark .pairings-list row:selected {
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

window.ui-liquid-glass.scheme-light .pairings-list row:selected {
    background-color: #1c71d8;
    background-image: linear-gradient(
        180deg,
        #2580eb 0%,
        #1c71d8 100%
    );
    border-color: #1354a3;
    color: #ffffff;
    box-shadow:
        0 3px 10px rgba(28, 113, 216, 0.28),
        inset 0 1px 0 rgba(255, 255, 255, 0.28);
}

window.ui-liquid-glass.scheme-light .pairings-list row:selected .dim-label,
window.ui-liquid-glass.scheme-light .pairings-list row:selected .dimmed {
    color: rgba(255, 255, 255, 0.92);
    opacity: 1;
}

window.ui-liquid-glass .workspace-card {
    border-radius: 20px;
    background-color: @view_bg_color;
    background-image: none;
}

window.ui-liquid-glass.scheme-dark .workspace-card {
    border: 1px solid alpha(white, 0.12);
    box-shadow: 0 8px 22px alpha(black, 0.18);
}

window.ui-liquid-glass.scheme-light .workspace-card {
    background-color: #f7f9fc;
    border: 1px solid rgba(15, 23, 42, 0.14);
    box-shadow: 0 8px 22px rgba(15, 23, 42, 0.09);
    color: #161a20;
}

window.ui-liquid-glass .workspace-header {
    padding: 12px 18px 10px 20px;
    border-bottom: 1px solid alpha(currentColor, 0.08);
}

window.ui-liquid-glass.scheme-light .workspace-header {
    background-color: rgba(255, 255, 255, 0.72);
    border-bottom: 1px solid rgba(15, 23, 42, 0.11);
}

window.ui-liquid-glass .workspace-card list.boxed-list {
    border-radius: 14px;
    background-color: @card_bg_color;
}

window.ui-liquid-glass.scheme-light .workspace-card list.boxed-list {
    background-color: #ffffff;
    border: 1px solid rgba(15, 23, 42, 0.13);
    box-shadow: 0 2px 8px rgba(15, 23, 42, 0.05);
}

window.ui-liquid-glass.scheme-light .workspace-card list.boxed-list > row {
    border-color: rgba(15, 23, 42, 0.09);
}

window.ui-liquid-glass .launch-bar {
    border-bottom-left-radius: 20px;
    border-bottom-right-radius: 20px;
}

window.ui-liquid-glass.scheme-light .launch-bar {
    background-color: rgba(255, 255, 255, 0.76);
    border-top: 1px solid rgba(15, 23, 42, 0.11);
}

window.ui-liquid-glass .glass-icon-btn {
    border-radius: 999px;
    min-width: 32px;
    min-height: 32px;
    padding: 0;
}

window.ui-liquid-glass.scheme-dark .glass-icon-btn {
    background-color: alpha(white, 0.12);
    border: 1px solid alpha(white, 0.20);
    box-shadow: inset 0 1px 0 alpha(white, 0.24);
}

window.ui-liquid-glass.scheme-dark .glass-icon-btn:hover {
    background-color: alpha(white, 0.20);
}

window.ui-liquid-glass.scheme-light .glass-icon-btn {
    background-color: #ffffff;
    border: 1px solid rgba(15, 23, 42, 0.22);
    color: #0b0e14;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.06);
}

window.ui-liquid-glass.scheme-light .glass-icon-btn:hover {
    background-color: #eef2f7;
    border-color: rgba(15, 23, 42, 0.28);
}

window.ui-liquid-glass .glass-pill-btn {
    border-radius: 999px;
}

window.ui-liquid-glass.scheme-dark .glass-pill-btn {
    background-color: alpha(white, 0.08);
    border: 1px solid alpha(white, 0.16);
}

window.ui-liquid-glass.scheme-dark .glass-pill-btn:hover {
    background-color: alpha(white, 0.15);
}

window.ui-liquid-glass.scheme-light .glass-pill-btn,
window.ui-liquid-glass.scheme-light .workspace-card list.boxed-list button:not(.suggested-action):not(.destructive-action):not(.flat):not(.seg-btn) {
    background-color: #ffffff;
    border: 1px solid rgba(15, 23, 42, 0.20);
    color: #161a20;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.05);
}

window.ui-liquid-glass.scheme-light .glass-pill-btn:hover,
window.ui-liquid-glass.scheme-light .workspace-card list.boxed-list button:not(.suggested-action):not(.destructive-action):not(.flat):not(.seg-btn):hover {
    background-color: #eef3f9;
    border-color: rgba(28, 113, 216, 0.45);
}

window.ui-liquid-glass.scheme-light button.suggested-action {
    background-color: #1c71d8;
    background-image: none;
    border: 1px solid #155ab0;
    color: #ffffff;
    font-weight: 600;
}

window.ui-liquid-glass.scheme-light button.suggested-action:hover {
    background-color: #2480eb;
}

window.ui-liquid-glass.scheme-light button.suggested-action:disabled {
    opacity: 0.48;
}

window.ui-liquid-glass.scheme-light button.destructive-action {
    background-color: rgba(192, 28, 40, 0.11);
    border: 1px solid rgba(192, 28, 40, 0.34);
    color: #b91c1c;
    font-weight: 600;
}

window.ui-liquid-glass.scheme-light button.destructive-action:hover {
    background-color: rgba(192, 28, 40, 0.18);
    border-color: rgba(192, 28, 40, 0.50);
}

window.ui-liquid-glass.scheme-light button.destructive-action:disabled {
    opacity: 0.45;
}

window.ui-liquid-glass.scheme-light switch:checked {
    background-color: #1c71d8;
    border-color: #155ab0;
}

/* Liquid Glass tab pill switcher */
window.ui-liquid-glass .workspace-tabs {
    border-radius: 999px;
    padding: 3px;
}

window.ui-liquid-glass.scheme-dark .workspace-tabs {
    background-color: alpha(white, 0.08);
    border: 1px solid alpha(white, 0.14);
}

window.ui-liquid-glass.scheme-light .workspace-tabs {
    background-color: rgba(15, 23, 42, 0.08);
    border: 1px solid rgba(15, 23, 42, 0.14);
}

window.ui-liquid-glass .workspace-tabs button.tab-btn {
    border-radius: 999px;
    padding: 4px 14px;
    min-height: 28px;
    border: 1px solid transparent;
    background-color: transparent;
    background-image: none;
    box-shadow: none;
    font-weight: 600;
}

window.ui-liquid-glass.scheme-light .workspace-tabs button.tab-btn {
    color: #111827;
}

window.ui-liquid-glass.scheme-light .workspace-tabs button.tab-btn:hover {
    background-color: rgba(255, 255, 255, 0.60);
    color: #0f172a;
}

window.ui-liquid-glass.scheme-dark .workspace-tabs button.tab-btn:checked {
    background-color: alpha(@accent_bg_color, 0.34);
    border-color: alpha(white, 0.24);
    box-shadow: inset 0 1px 0 alpha(white, 0.26);
}

window.ui-liquid-glass.scheme-light .workspace-tabs button.tab-btn:checked {
    background-color: #1c71d8;
    border-color: #1354a3;
    color: #ffffff;
    box-shadow: 0 2px 6px rgba(28, 113, 216, 0.28);
}

window.ui-liquid-glass .settings-segmented {
    border-radius: 999px;
}

window.ui-liquid-glass .settings-segmented button.seg-btn {
    border-radius: 0;
    padding: 4px 13px;
    min-height: 28px;
    font-weight: 500;
}

window.ui-liquid-glass .settings-segmented button.seg-btn:first-child {
    border-top-left-radius: 999px;
    border-bottom-left-radius: 999px;
}

window.ui-liquid-glass .settings-segmented button.seg-btn:last-child {
    border-top-right-radius: 999px;
    border-bottom-right-radius: 999px;
}

window.ui-liquid-glass.scheme-dark .settings-segmented button.seg-btn:checked {
    background-color: #3584e4;
    border-color: #62a0ea;
    color: #ffffff;
    font-weight: 700;
}

window.ui-liquid-glass.scheme-light .settings-segmented button.seg-btn {
    background-color: #eef2f7;
    background-image: none;
    border: 1px solid rgba(15, 23, 42, 0.24);
    color: #0b0e14;
    box-shadow: none;
}

window.ui-liquid-glass.scheme-light .settings-segmented button.seg-btn:hover {
    background-color: #e2e8f0;
    color: #0f172a;
}

window.ui-liquid-glass.scheme-light .settings-segmented button.seg-btn:checked {
    background-color: #1c71d8;
    background-image: linear-gradient(180deg, #2580eb 0%, #1c71d8 100%);
    border-color: #1354a3;
    color: #ffffff;
    font-weight: 700;
    box-shadow: 0 2px 5px rgba(28, 113, 216, 0.28);
}

/* ==========================================================================
   UI Style: KDE Breeze (Dark & Light)
   ========================================================================== */
window.ui-breeze.scheme-dark,
window.ui-breeze.scheme-dark.background,
window.ui-breeze.scheme-dark.csd,
window.ui-breeze.scheme-dark.solid-csd,
window.ui-breeze.scheme-dark .fling-shell,
window.ui-breeze.scheme-dark paned.fling-paned {
    background-color: #202326;
    color: #eff0f1;
}

window.ui-breeze.scheme-light,
window.ui-breeze.scheme-light.background,
window.ui-breeze.scheme-light.csd,
window.ui-breeze.scheme-light.solid-csd,
window.ui-breeze.scheme-light .fling-shell,
window.ui-breeze.scheme-light paned.fling-paned {
    background-color: #eff0f1;
    color: #232629;
}

/* Crisp 1px Breeze split-pane divider */
window.ui-breeze paned.fling-paned > separator,
window.ui-breeze paned.fling-paned > separator.wide,
window.ui-breeze paned.fling-paned > separator:hover,
window.ui-breeze paned.fling-paned > separator.wide:hover,
window.ui-breeze paned.fling-paned > separator:active,
window.ui-breeze paned.fling-paned > separator.wide:active {
    min-width: 1px;
    min-height: 1px;
    background-image: none;
    border: none;
    box-shadow: none;
    margin: 0;
    padding: 0;
}

window.ui-breeze.scheme-dark paned.fling-paned > separator {
    background-color: #3b4045;
}

window.ui-breeze.scheme-light paned.fling-paned > separator {
    background-color: #b8bec4;
}

window.ui-breeze .pairings-glass-card {
    border-radius: 0;
    background-image: none;
    border: none;
    box-shadow: none;
}

window.ui-breeze.scheme-dark .pairings-glass-card {
    background-color: #232629;
}

window.ui-breeze.scheme-light .pairings-glass-card {
    background-color: #eff0f1;
    color: #232629;
}

window.ui-breeze .pairings-card-header {
    padding: 11px 12px 10px 14px;
}

window.ui-breeze.scheme-dark .pairings-card-header {
    background-color: #2a2e32;
    border-bottom: 1px solid #3b4045;
}

window.ui-breeze.scheme-light .pairings-card-header {
    background-color: #e3e5e7;
    border-bottom: 1px solid #b8bec4;
    color: #232629;
}

window.ui-breeze .pairings-card-title {
    font-size: 15px;
    font-weight: 700;
    letter-spacing: 0;
}

window.ui-breeze .pairings-search {
    border-radius: 5px;
    min-height: 32px;
    box-shadow: none;
    background-image: none;
}

window.ui-breeze.scheme-dark .pairings-search {
    background-color: #1b1e20;
    border: 1px solid #4d5359;
    color: #eff0f1;
}

window.ui-breeze.scheme-light .pairings-search {
    background-color: #ffffff;
    border: 1px solid #b3bac1;
    color: #232629;
}

window.ui-breeze .pairings-search:focus-within {
    border-color: #2980b9;
}

window.ui-breeze.scheme-dark .pairings-search:focus-within {
    border-color: #3daee9;
}

window.ui-breeze .pairings-list row {
    border-radius: 5px;
    margin: 1px 0;
    padding: 2px 4px;
    border: 1px solid transparent;
    background-image: none;
    box-shadow: none;
    transition: background-color 110ms ease, border-color 110ms ease;
}

window.ui-breeze.scheme-dark .pairings-list row:hover {
    background-color: rgba(61, 174, 233, 0.10);
    border-color: rgba(61, 174, 233, 0.35);
}

window.ui-breeze.scheme-light .pairings-list row:hover {
    background-color: rgba(41, 128, 185, 0.12);
    border-color: rgba(41, 128, 185, 0.42);
}

window.ui-breeze.scheme-dark .pairings-list row:selected {
    background-color: rgba(61, 174, 233, 0.24);
    border-color: #3daee9;
    color: #eff0f1;
}

window.ui-breeze.scheme-light .pairings-list row:selected {
    background-color: #2980b9;
    border-color: #1b5c87;
    color: #ffffff;
}

window.ui-breeze.scheme-light .pairings-list row:selected .dim-label,
window.ui-breeze.scheme-light .pairings-list row:selected .dimmed {
    color: rgba(255, 255, 255, 0.94);
    opacity: 1;
}

window.ui-breeze .workspace-card {
    border-radius: 0;
    background-image: none;
    border: none;
    box-shadow: none;
}

window.ui-breeze.scheme-dark .workspace-card {
    background-color: #1b1e20;
}

window.ui-breeze.scheme-light .workspace-card {
    background-color: #f5f6f7;
    color: #232629;
}

window.ui-breeze .workspace-header {
    padding: 10px 16px 9px 18px;
}

window.ui-breeze.scheme-dark .workspace-header {
    background-color: #2a2e32;
    border-bottom: 1px solid #3b4045;
}

window.ui-breeze.scheme-light .workspace-header {
    background-color: #e3e5e7;
    border-bottom: 1px solid #b8bec4;
    color: #232629;
}

window.ui-breeze .workspace-title {
    font-size: 15px;
    font-weight: 700;
}

window.ui-breeze .workspace-card list.boxed-list {
    border-radius: 6px;
    box-shadow: none;
}

window.ui-breeze.scheme-dark .workspace-card list.boxed-list {
    background-color: #232629;
    border: 1px solid #3b4045;
}

window.ui-breeze.scheme-light .workspace-card list.boxed-list {
    background-color: #ffffff;
    border: 1px solid #c2c7cc;
}

window.ui-breeze .workspace-card list.boxed-list > row {
    border-radius: 0;
}

window.ui-breeze.scheme-light .workspace-card list.boxed-list > row {
    border-color: #e2e5e8;
}

/* Breeze buttons: crisp 5px corners and signature Breeze Blue hover border */
window.ui-breeze .glass-icon-btn {
    border-radius: 5px;
    min-width: 30px;
    min-height: 30px;
    padding: 0;
    background-image: none;
    box-shadow: none;
}

window.ui-breeze.scheme-dark .glass-icon-btn,
window.ui-breeze.scheme-dark .glass-pill-btn {
    background-color: #31363b;
    border: 1px solid #4d5359;
    color: #eff0f1;
    border-radius: 5px;
    background-image: none;
    box-shadow: none;
}

window.ui-breeze.scheme-light .glass-icon-btn,
window.ui-breeze.scheme-light .glass-pill-btn,
window.ui-breeze.scheme-light .workspace-card list.boxed-list button:not(.suggested-action):not(.destructive-action):not(.flat):not(.seg-btn) {
    background-color: #fcfcfc;
    border: 1px solid #b3bac1;
    color: #232629;
    border-radius: 5px;
    background-image: none;
    box-shadow: none;
}

window.ui-breeze .glass-icon-btn:hover,
window.ui-breeze .glass-pill-btn:hover {
    border-color: #3daee9;
}

window.ui-breeze.scheme-dark .glass-icon-btn:hover,
window.ui-breeze.scheme-dark .glass-pill-btn:hover {
    background-color: #383e44;
}

window.ui-breeze.scheme-light .glass-icon-btn:hover,
window.ui-breeze.scheme-light .glass-pill-btn:hover,
window.ui-breeze.scheme-light .workspace-card list.boxed-list button:not(.suggested-action):not(.destructive-action):not(.flat):not(.seg-btn):hover {
    background-color: #e8f5fc;
    border-color: #2980b9;
}

window.ui-breeze button.pill {
    border-radius: 5px;
}

window.ui-breeze.scheme-dark button.suggested-action {
    border-radius: 5px;
    background-color: #3daee9;
    background-image: none;
    border: 1px solid #2980b9;
    color: #ffffff;
    font-weight: 600;
    box-shadow: none;
}

window.ui-breeze.scheme-dark button.suggested-action:hover {
    background-color: #54b9ee;
    border-color: #3daee9;
}

window.ui-breeze.scheme-light button.suggested-action {
    border-radius: 5px;
    background-color: #2980b9;
    background-image: none;
    border: 1px solid #1f6694;
    color: #ffffff;
    font-weight: 600;
    box-shadow: none;
}

window.ui-breeze.scheme-light button.suggested-action:hover {
    background-color: #3498db;
    border-color: #2980b9;
}

window.ui-breeze button.suggested-action:disabled {
    opacity: 0.48;
}

window.ui-breeze.scheme-light button.destructive-action {
    border-radius: 5px;
    background-color: rgba(218, 68, 83, 0.12);
    border: 1px solid rgba(218, 68, 83, 0.42);
    color: #b82534;
    font-weight: 600;
}

window.ui-breeze.scheme-light button.destructive-action:hover {
    background-color: rgba(218, 68, 83, 0.20);
    border-color: #da4453;
}

window.ui-breeze.scheme-light button.destructive-action:disabled {
    opacity: 0.45;
}

window.ui-breeze.scheme-light switch:checked {
    background-color: #2980b9;
    border-color: #1f6694;
}

window.ui-breeze .pill-badge {
    border-radius: 4px;
    padding: 2px 8px;
}

window.ui-breeze.scheme-dark .accent-badge {
    background-color: rgba(61, 174, 233, 0.22);
    color: #6cc5f2;
    border: 1px solid rgba(61, 174, 233, 0.45);
}

window.ui-breeze.scheme-light .accent-badge {
    background-color: rgba(41, 128, 185, 0.15);
    color: #155d8a;
    border: 1px solid rgba(41, 128, 185, 0.42);
}

/* Breeze Tab Switcher with signature bottom accent bar */
window.ui-breeze .workspace-tabs {
    border-radius: 5px;
    padding: 0;
    background-color: transparent;
    border: none;
}

window.ui-breeze .workspace-tabs button.tab-btn {
    border-radius: 4px 4px 0 0;
    padding: 5px 14px;
    min-height: 30px;
    border: none;
    border-bottom: 2px solid transparent;
    background-color: transparent;
    background-image: none;
    box-shadow: none;
    font-weight: 600;
}

window.ui-breeze.scheme-light .workspace-tabs button.tab-btn {
    color: #0b0e14;
}

window.ui-breeze.scheme-dark .workspace-tabs button.tab-btn:hover {
    background-color: rgba(61, 174, 233, 0.10);
}

window.ui-breeze.scheme-light .workspace-tabs button.tab-btn:hover {
    background-color: rgba(41, 128, 185, 0.12);
}

window.ui-breeze.scheme-dark .workspace-tabs button.tab-btn:checked {
    background-color: rgba(61, 174, 233, 0.16);
    border-bottom: 2px solid #3daee9;
    color: #6cc5f2;
}

window.ui-breeze.scheme-light .workspace-tabs button.tab-btn:checked {
    background-color: #d2eaf9;
    border: 1px solid rgba(41, 128, 185, 0.38);
    border-bottom: 3px solid #2980b9;
    color: #0f4c75;
    font-weight: 700;
}

window.ui-breeze .settings-segmented button.seg-btn {
    border-radius: 0;
    padding: 4px 13px;
    min-height: 28px;
    font-weight: 500;
}

window.ui-breeze .settings-segmented button.seg-btn:first-child {
    border-top-left-radius: 4px;
    border-bottom-left-radius: 4px;
}

window.ui-breeze .settings-segmented button.seg-btn:last-child {
    border-top-right-radius: 4px;
    border-bottom-right-radius: 4px;
}

window.ui-breeze.scheme-light .settings-segmented button.seg-btn {
    background-color: #f0f2f4;
    background-image: none;
    border: 1px solid #aeb6be;
    color: #0b0e14;
    box-shadow: none;
}

window.ui-breeze.scheme-light .settings-segmented button.seg-btn:hover {
    background-color: #e2eff8;
    border-color: #2980b9;
}

window.ui-breeze.scheme-dark .settings-segmented button.seg-btn:checked {
    background-color: #2980b9;
    border-color: #3daee9;
    color: #ffffff;
    font-weight: 700;
}

window.ui-breeze.scheme-light .settings-segmented button.seg-btn:checked {
    background-color: #2980b9;
    background-image: none;
    border-color: #1b5c87;
    color: #ffffff;
    font-weight: 700;
    box-shadow: none;
}

window.ui-breeze .launch-bar {
    border-radius: 0;
}

window.ui-breeze.scheme-dark .launch-bar {
    background-color: #2a2e32;
    border-top: 1px solid #3b4045;
}

window.ui-breeze.scheme-light .launch-bar {
    background-color: #e3e5e7;
    border-top: 1px solid #b8bec4;
    color: #232629;
}
"""


def _theme_hint_is_dark(gtk_theme: str) -> bool:
    """Return True if an environment GTK_THEME string explicitly requests a dark variant."""
    low = gtk_theme.strip().lower()
    return low.endswith(("-dark", ":dark", "_dark")) or low == "dark"


def color_scheme_to_adw(
    scheme: ColorScheme,
    initial_gtk_theme: str | None = None,
) -> Adw.ColorScheme:
    """Map an AppSettings color_scheme string to Libadwaita's Adw.ColorScheme."""
    theme_hint = (
        (get_original_gtk_theme() or _INITIAL_GTK_THEME)
        if initial_gtk_theme is None
        else initial_gtk_theme
    )
    if scheme == "light":
        return Adw.ColorScheme.FORCE_LIGHT
    if scheme == "dark":
        return Adw.ColorScheme.FORCE_DARK
    if _theme_hint_is_dark(theme_hint):
        return Adw.ColorScheme.PREFER_DARK
    return Adw.ColorScheme.DEFAULT


class FlingLauncherApp(Adw.Application):
    """GTK4 / Libadwaita application."""

    def __init__(self) -> None:
        prepare_gtk_environment()
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self._window: MainWindow | None = None
        self._settings_store = SettingsStore()

    @property
    def settings_store(self) -> SettingsStore:
        return self._settings_store

    def apply_settings(self, settings: AppSettings) -> None:
        """Apply color scheme and UI style immediately across the running application."""
        style_manager = Adw.StyleManager.get_default()
        style_manager.set_color_scheme(color_scheme_to_adw(settings.color_scheme))
        if self._window is not None:
            self._window.apply_appearance(settings, is_dark=style_manager.get_dark())

    def _on_style_manager_dark_changed(self, style_manager: Adw.StyleManager, _pspec: object) -> None:
        if self._window is not None:
            self._window.apply_appearance(
                self._settings_store.settings,
                is_dark=style_manager.get_dark(),
            )

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<Control>q"])
        self.set_accels_for_action("window.close", ["<Control>w"])

        provider = Gtk.CssProvider()
        provider.load_from_string(APP_CSS)
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1
            )
        style_manager = Adw.StyleManager.get_default()
        style_manager.connect("notify::dark", self._on_style_manager_dark_changed)
        style_manager.set_color_scheme(
            color_scheme_to_adw(self._settings_store.settings.color_scheme)
        )

    def do_activate(self) -> None:
        if self._window is None:
            self._window = MainWindow(self, settings_store=self._settings_store)
            self.apply_settings(self._settings_store.settings)
        self._window.present()


def run_gui(argv: list[str] | None = None) -> int:
    app = FlingLauncherApp()
    return app.run(argv)
