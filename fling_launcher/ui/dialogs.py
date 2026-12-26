"""Dialogs for picking Steam games, configuring custom games, and archive EXE selection."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from ..models import SteamGame
from ..trainers import score_game_match


class SteamGamePickerDialog(Adw.Dialog):
    """Searchable modal dialog for choosing an installed Steam game or Non-Steam shortcut."""

    def __init__(
        self,
        games: list[SteamGame],
        detected_game: str = "",
        missing_libraries: Optional[list[Path]] = None,
        on_select: Optional[Callable[[SteamGame], None]] = None,
    ) -> None:
        super().__init__()
        self.set_title("Select Steam Game")
        self.set_content_width(600)
        self.set_content_height(560)

        self._all_games = list(games)
        self._detected_game = detected_game.strip()
        self._on_select = on_select

        # Compute match scores when a trainer is already selected
        self._scores: dict[int, float] = {}
        if self._detected_game:
            for g in self._all_games:
                self._scores[g.appid] = score_game_match(self._detected_game, g.name)

        toolbar_view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(True)
        toolbar_view.add_top_bar(header)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content_box.set_margin_top(12)
        content_box.set_margin_bottom(12)
        content_box.set_margin_start(14)
        content_box.set_margin_end(14)

        # Search bar
        self._search_entry = Gtk.SearchEntry()
        self._search_entry.set_placeholder_text("Search installed Steam games or AppID…")
        self._search_entry.connect("search-changed", self._on_search_changed)
        content_box.append(self._search_entry)

        # Hint if trainer matched a game
        if self._detected_game:
            hint = Gtk.Label(
                label=f"Showing best matches for trainer target: “{self._detected_game}”"
            )
            hint.set_xalign(0)
            hint.add_css_class("dim-label")
            hint.add_css_class("caption")
            content_box.append(hint)

        # Unmounted Steam library warning if any
        if missing_libraries:
            paths_str = ", ".join(str(p) for p in missing_libraries)
            banner = Adw.Banner()
            banner.set_title(f"Unmounted Steam library skipped: {paths_str}")
            banner.set_revealed(True)
            content_box.append(banner)

        # Scrolled list of games
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._listbox = Gtk.ListBox()
        self._listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self._listbox.add_css_class("boxed-list")
        scrolled.set_child(self._listbox)
        content_box.append(scrolled)

        self._empty_status = Adw.StatusPage()
        self._empty_status.set_icon_name("system-search-symbolic")
        self._empty_status.set_title("No Matching Steam Games")
        self._empty_status.set_description(
            "Make sure your game is installed in Steam or use “Custom / Non-Steam .exe” instead."
        )
        self._empty_status.set_visible(False)
        content_box.append(self._empty_status)

        toolbar_view.set_content(content_box)
        self.set_child(toolbar_view)

        self._populate("")

    def _populate(self, query: str) -> None:
        while True:
            child = self._listbox.get_first_child()
            if child is None:
                break
            self._listbox.remove(child)

        q = query.strip().lower()
        filtered: list[SteamGame] = []
        for g in self._all_games:
            if not q or q in g.name.lower() or q in str(g.appid):
                filtered.append(g)

        # Sort: best trainer match first, then has_prefix, then alphabetical
        filtered.sort(
            key=lambda g: (
                -(self._scores.get(g.appid, 0.0) if self._scores.get(g.appid, 0.0) >= 0.45 else 0.0),
                not g.has_prefix,
                g.name.lower(),
            )
        )

        self._empty_status.set_visible(len(filtered) == 0)
        self._listbox.set_visible(len(filtered) > 0)

        for game in filtered:
            row = Adw.ActionRow()
            row.set_title(GLib.markup_escape_text(game.name))
            subtitle = game.display_subtitle
            if game.proton_tool_id:
                subtitle += f" • {game.proton_tool_id}"
            row.set_subtitle(GLib.markup_escape_text(subtitle))
            row.set_activatable(True)

            score = self._scores.get(game.appid, 0.0)
            if score >= 0.55:
                badge = Gtk.Label(label="Best Match" if score >= 0.80 else "Likely Match")
                badge.add_css_class("pill-badge")
                badge.add_css_class("match-badge")
                badge.set_valign(Gtk.Align.CENTER)
                row.add_suffix(badge)

            status_icon = Gtk.Image.new_from_icon_name(
                "emblem-ok-symbolic" if game.has_prefix else "dialog-warning-symbolic"
            )
            status_icon.set_tooltip_text(
                "Proton prefix detected"
                if game.has_prefix
                else "No Proton prefix found yet — launch the game once via Proton in Steam"
            )
            status_icon.add_css_class("success" if game.has_prefix else "warning")
            row.add_suffix(status_icon)

            arrow = Gtk.Image.new_from_icon_name("go-next-symbolic")
            row.add_suffix(arrow)
            row.connect("activated", self._on_row_activated, game)
            self._listbox.append(row)

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self._populate(entry.get_text())

    def _on_row_activated(self, _row: Adw.ActionRow, game: SteamGame) -> None:
        if self._on_select:
            self._on_select(game)
        self.close()


class CustomGameDialog(Adw.Dialog):
    """Dialog for selecting a non-Steam / standalone Windows game .exe and optional prefix."""

    def __init__(
        self,
        parent_window: Gtk.Window,
        initial_name: str = "",
        initial_exe: str = "",
        initial_prefix: str = "",
        initial_args: str = "",
        on_confirm: Optional[Callable[[str, str, str, str], None]] = None,
    ) -> None:
        super().__init__()
        self.set_title("Custom / Non-Steam Windows Game")
        self.set_content_width(540)
        self.set_content_height(420)
        self._parent_window = parent_window
        self._on_confirm = on_confirm

        toolbar_view = Adw.ToolbarView()
        header = Adw.HeaderBar()

        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda *_: self.close())
        header.pack_start(cancel_btn)

        save_btn = Gtk.Button(label="Select Game")
        save_btn.add_css_class("suggested-action")
        save_btn.connect("clicked", self._on_save_clicked)
        header.pack_end(save_btn)
        toolbar_view.add_top_bar(header)

        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(
            title="Game Executable",
            description="Choose any Windows .exe game (GOG, Epic, Lutris, DRM-free) to run in a shared Proton/Wine prefix with your FLiNG trainer.",
        )

        self._name_row = Adw.EntryRow(title="Game Name")
        self._name_row.set_text(initial_name)
        group.add(self._name_row)

        self._exe_row = Adw.EntryRow(title="Game .exe Path")
        self._exe_row.set_text(initial_exe)
        browse_exe = Gtk.Button(icon_name="document-open-symbolic", tooltip_text="Browse for game .exe")
        browse_exe.set_valign(Gtk.Align.CENTER)
        browse_exe.connect("clicked", self._browse_exe)
        self._exe_row.add_suffix(browse_exe)
        group.add(self._exe_row)

        self._prefix_row = Adw.EntryRow(title="Wine / Proton Prefix (Optional)")
        self._prefix_row.set_text(initial_prefix)
        browse_pfx = Gtk.Button(
            icon_name="folder-open-symbolic", tooltip_text="Browse for Wine/Proton prefix directory"
        )
        browse_pfx.set_valign(Gtk.Align.CENTER)
        browse_pfx.connect("clicked", self._browse_prefix)
        self._prefix_row.add_suffix(browse_pfx)
        group.add(self._prefix_row)

        self._args_row = Adw.EntryRow(title="Launch Arguments (Optional)")
        self._args_row.set_text(initial_args)
        group.add(self._args_row)

        page.add(group)
        toolbar_view.set_content(page)
        self.set_child(toolbar_view)

    def _browse_exe(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileDialog(title="Select Windows Game Executable")
        flt = Gtk.FileFilter()
        flt.set_name("Windows Executables (*.exe)")
        flt.add_pattern("*.exe")
        flt.add_pattern("*.EXE")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(flt)
        all_flt = Gtk.FileFilter()
        all_flt.set_name("All Files")
        all_flt.add_pattern("*")
        filters.append(all_flt)
        dialog.set_filters(filters)

        games_dir = Path.home() / "Games"
        try:
            if games_dir.is_dir():
                dialog.set_initial_folder(Gio.File.new_for_path(str(games_dir)))
        except OSError:
            pass

        def on_done(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                gfile = dlg.open_finish(res)
            except GLib.Error:
                return
            if gfile and gfile.get_path():
                path = Path(gfile.get_path())
                self._exe_row.set_text(str(path))
                if not self._name_row.get_text().strip():
                    self._name_row.set_text(path.parent.name or path.stem)

        dialog.open(self._parent_window, None, on_done)

    def _browse_prefix(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileDialog(title="Select Wine or Proton Prefix Folder")

        def on_done(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                gfile = dlg.select_folder_finish(res)
            except GLib.Error:
                return
            if gfile and gfile.get_path():
                self._prefix_row.set_text(gfile.get_path())

        dialog.select_folder(self._parent_window, None, on_done)

    def _on_save_clicked(self, _btn: Gtk.Button) -> None:
        exe = self._exe_row.get_text().strip()
        if not exe:
            return
        name = self._name_row.get_text().strip() or Path(exe).stem
        prefix = self._prefix_row.get_text().strip()
        args = self._args_row.get_text().strip()
        if self._on_confirm:
            self._on_confirm(name, exe, prefix, args)
        self.close()


class ArchiveExePickerDialog(Adw.Dialog):
    """Lets the user pick which .exe inside a multi-exe FLiNG archive to run."""

    def __init__(
        self,
        exes: list[Path],
        current: Path,
        on_select: Callable[[Path], None],
    ) -> None:
        super().__init__()
        self.set_title("Choose Trainer Executable")
        self.set_content_width(480)
        self.set_content_height(340)
        self._on_select = on_select

        toolbar_view = Adw.ToolbarView()
        toolbar_view.add_top_bar(Adw.HeaderBar())

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(14)
        box.set_margin_end(14)

        lbl = Gtk.Label(
            label="This archive contains multiple .exe files. Select the FLiNG trainer executable:"
        )
        lbl.set_wrap(True)
        lbl.set_xalign(0)
        box.append(lbl)

        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        listbox.add_css_class("boxed-list")
        for exe in exes:
            row = Adw.ActionRow()
            row.set_title(GLib.markup_escape_text(exe.name))
            row.set_subtitle(GLib.markup_escape_text(str(exe.parent)))
            row.set_activatable(True)
            if exe == current:
                check = Gtk.Image.new_from_icon_name("object-select-symbolic")
                row.add_suffix(check)
            row.connect("activated", self._pick, exe)
            listbox.append(row)
        box.append(listbox)

        toolbar_view.set_content(box)
        self.set_child(toolbar_view)

    def _pick(self, _row: Adw.ActionRow, exe: Path) -> None:
        self._on_select(exe)
        self.close()
