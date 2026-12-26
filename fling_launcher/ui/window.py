"""Main GTK4 + Libadwaita window for FLiNG Launcher."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .. import APP_NAME, __version__
from ..models import (
    AppSettings,
    ColorScheme,
    LaunchProfile,
    ProtonInstallation,
    SteamGame,
    TrainerMetadata,
    UiStyle,
)
from ..paths import (
    get_config_dir,
    get_data_dir,
    get_default_bin_dir,
    get_original_gtk_theme,
    get_prefixes_dir,
    resolve_default_wine_prefix,
    resolve_downloads_dir,
)
from ..runner import (
    DependencyInstallSession,
    LaunchSession,
    check_prefix_has_dotnet,
    is_trainer_already_active,
)
from ..steam import discover_steam_games, get_primary_steam_root
from ..store import ProfileStore, SettingsStore
from ..trainers import (
    SUPPORTED_TRAINER_EXTS,
    find_best_matching_games,
    inspect_trainer_path,
)
from .dialogs import ArchiveExePickerDialog, CustomGameDialog, SteamGamePickerDialog

STEAM_RUNNERS = [
    ("proton_runinprefix", "Proton runinprefix (Recommended)"),
    ("protontricks", "Protontricks (protontricks-launch)"),
]

CUSTOM_RUNNERS = [
    ("proton_direct", "Proton (Valve Proton / GE-Proton)"),
    ("umu", "UMU Launcher (umu-run)"),
    ("wine", "System Wine (wine)"),
]


def _parse_extra_env(raw: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for chunk in raw.replace("\n", ",").split(","):
        item = chunk.strip()
        if "=" in item:
            k, v = item.split("=", 1)
            k = k.strip()
            if k:
                env[k] = v.strip()
    return env


def _format_extra_env(env: dict[str, str]) -> str:
    return ", ".join(f"{k}={v}" for k, v in env.items())


class MainWindow(Adw.ApplicationWindow):
    """Main application window with saved profiles sidebar and pairing/launch workspace."""

    def __init__(
        self,
        app: Adw.Application,
        settings_store: Optional[SettingsStore] = None,
    ) -> None:
        super().__init__(application=app, title=APP_NAME)
        self.set_decorated(True)
        self.set_resizable(True)
        self.add_css_class("fling-window")
        self.set_default_size(1100, 760)
        self.set_size_request(780, 540)

        self._store = ProfileStore()
        self._settings_store = settings_store or SettingsStore()
        self._steam_games: list[SteamGame] = []
        self._protons: list[ProtonInstallation] = []
        self._missing_libraries: list[Path] = []

        self._active_profile: LaunchProfile = LaunchProfile()
        self._current_trainer_meta: Optional[TrainerMetadata] = None
        self._suggested_game: Optional[SteamGame] = None
        self._session: Optional[LaunchSession] = None
        self._deps_session: Optional[DependencyInstallSession] = None
        self._updating_ui = False
        self._active_tab = "launcher"

        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)

        # Frameless resizable paned shell: thin outer border and constant 10px clean gap between cards
        self._shell_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self._shell_paned.add_css_class("fling-shell")
        self._shell_paned.add_css_class("fling-paned")
        self._shell_paned.set_wide_handle(False)
        self._shell_paned.set_resize_start_child(False)
        self._shell_paned.set_shrink_start_child(False)
        self._shell_paned.set_resize_end_child(True)
        self._shell_paned.set_shrink_end_child(False)
        self._shell_paned.set_position(290)
        self._shell_paned.set_margin_top(6)
        self._shell_paned.set_margin_bottom(6)
        self._shell_paned.set_margin_start(6)
        self._shell_paned.set_margin_end(6)
        self._toast_overlay.set_child(self._shell_paned)

        self._build_sidebar()
        self._build_content()
        self._setup_drag_and_drop()

        # Apply saved appearance (UI style + dark/light class)
        style_manager = Adw.StyleManager.get_default()
        self.apply_appearance(self._settings_store.settings, is_dark=style_manager.get_dark())
        self._sync_settings_ui()

        # Load Steam games & Proton installations
        self._refresh_steam_data(silent=True)
        self._refresh_sidebar()

        if self._store.profiles:
            self._load_profile(self._store.profiles[0])
        else:
            self._new_profile()

    def apply_appearance(self, settings: AppSettings, is_dark: bool) -> None:
        """Apply UI style (Liquid Glass / Breeze) and color-scheme CSS classes."""
        self.remove_css_class("ui-liquid-glass")
        self.remove_css_class("ui-breeze")
        self.add_css_class("ui-breeze" if settings.ui_style == "breeze" else "ui-liquid-glass")

        self.remove_css_class("scheme-dark")
        self.remove_css_class("scheme-light")
        self.add_css_class("scheme-dark" if is_dark else "scheme-light")

        margin = 0 if settings.ui_style == "breeze" else 6
        self._shell_paned.set_margin_top(margin)
        self._shell_paned.set_margin_bottom(margin)
        self._shell_paned.set_margin_start(margin)
        self._shell_paned.set_margin_end(margin)
        self._sync_window_controls_visibility()

    def _sync_window_controls_visibility(self) -> None:
        """Show native window controls (or a fallback close button) when enabled in settings."""
        show = self._settings_store.settings.show_window_controls
        if not show:
            self._start_window_controls.set_visible(False)
            self._end_window_controls.set_visible(False)
            self._fallback_close_btn.set_visible(False)
            return

        start_empty = self._start_window_controls.get_empty()
        end_empty = self._end_window_controls.get_empty()
        self._start_window_controls.set_visible(not start_empty)
        self._end_window_controls.set_visible(not end_empty)
        # Guarantee a visible close button even when the desktop decoration-layout is empty
        self._fallback_close_btn.set_visible(start_empty and end_empty)

    # ------------------------------------------------------------------
    # Standalone Pairings Liquid Glass Card
    # ------------------------------------------------------------------
    def _build_sidebar(self) -> None:
        pairings_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        pairings_card.add_css_class("pairings-glass-card")
        pairings_card.set_size_request(230, -1)
        pairings_card.set_vexpand(True)
        pairings_card.set_overflow(Gtk.Overflow.HIDDEN)

        # Draggable header strip (includes start-side window controls on left-button desktops)
        drag_handle = Gtk.WindowHandle()
        card_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        card_header.add_css_class("pairings-card-header")

        self._start_window_controls = Gtk.WindowControls.new(Gtk.PackType.START)
        self._start_window_controls.set_valign(Gtk.Align.CENTER)
        self._start_window_controls.connect(
            "notify::empty", lambda *_: self._sync_window_controls_visibility()
        )
        card_header.append(self._start_window_controls)

        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        title_box.set_hexpand(True)

        title_lbl = Gtk.Label(label="Pairings")
        title_lbl.set_xalign(0)
        title_lbl.add_css_class("pairings-card-title")
        title_box.append(title_lbl)

        self._pairings_count_lbl = Gtk.Label(label="Saved setups")
        self._pairings_count_lbl.set_xalign(0)
        self._pairings_count_lbl.add_css_class("dim-label")
        self._pairings_count_lbl.add_css_class("caption")
        title_box.append(self._pairings_count_lbl)

        card_header.append(title_box)

        new_btn = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New Trainer Pairing")
        new_btn.add_css_class("glass-icon-btn")
        new_btn.set_valign(Gtk.Align.CENTER)
        new_btn.connect("clicked", lambda *_: self._new_profile())
        card_header.append(new_btn)

        refresh_btn = Gtk.Button(
            icon_name="view-refresh-symbolic", tooltip_text="Rescan Steam Libraries & Proton"
        )
        refresh_btn.add_css_class("glass-icon-btn")
        refresh_btn.set_valign(Gtk.Align.CENTER)
        refresh_btn.connect("clicked", lambda *_: self._refresh_steam_data(silent=False))
        card_header.append(refresh_btn)

        drag_handle.set_child(card_header)
        pairings_card.append(drag_handle)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(4)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_vexpand(True)

        self._profile_search = Gtk.SearchEntry(placeholder_text="Filter pairings…")
        self._profile_search.add_css_class("pairings-search")
        self._profile_search.connect("search-changed", lambda *_: self._refresh_sidebar())
        box.append(self._profile_search)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._sidebar_list = Gtk.ListBox()
        self._sidebar_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._sidebar_list.add_css_class("pairings-list")
        self._sidebar_list.connect("row-selected", self._on_sidebar_row_selected)
        scrolled.set_child(self._sidebar_list)
        box.append(scrolled)

        self._sidebar_empty = Gtk.Label(
            label="No saved pairings yet.\nPick a FLiNG trainer and its game on the right, then click Save or Launch!"
        )
        self._sidebar_empty.set_wrap(True)
        self._sidebar_empty.set_justify(Gtk.Justification.CENTER)
        self._sidebar_empty.add_css_class("dim-label")
        self._sidebar_empty.set_margin_top(24)
        self._sidebar_empty.set_margin_start(12)
        self._sidebar_empty.set_margin_end(12)
        box.append(self._sidebar_empty)

        pairings_card.append(box)
        self._shell_paned.set_start_child(pairings_card)

    # ------------------------------------------------------------------
    # Main Content Workspace Card (No Top Window Decorations)
    # ------------------------------------------------------------------
    def _build_content(self) -> None:
        workspace_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        workspace_card.add_css_class("workspace-card")
        workspace_card.set_size_request(520, -1)
        workspace_card.set_hexpand(True)
        workspace_card.set_vexpand(True)
        workspace_card.set_overflow(Gtk.Overflow.HIDDEN)

        # Inline draggable header bar inside the workspace card
        drag_handle = Gtk.WindowHandle()
        header_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header_box.add_css_class("workspace-header")

        title_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        title_col.set_hexpand(True)

        self._workspace_title_lbl = Gtk.Label(label=APP_NAME)
        self._workspace_title_lbl.set_xalign(0)
        self._workspace_title_lbl.set_ellipsize(3)
        self._workspace_title_lbl.add_css_class("workspace-title")
        title_col.append(self._workspace_title_lbl)

        self._workspace_subtitle_lbl = Gtk.Label(label="New Pairing")
        self._workspace_subtitle_lbl.set_xalign(0)
        self._workspace_subtitle_lbl.set_ellipsize(3)
        self._workspace_subtitle_lbl.add_css_class("dim-label")
        self._workspace_subtitle_lbl.add_css_class("caption")
        title_col.append(self._workspace_subtitle_lbl)

        header_box.append(title_col)

        self._delete_btn = Gtk.Button(
            icon_name="user-trash-symbolic", tooltip_text="Delete saved pairing"
        )
        self._delete_btn.add_css_class("glass-icon-btn")
        self._delete_btn.add_css_class("destructive-action")
        self._delete_btn.set_valign(Gtk.Align.CENTER)
        self._delete_btn.connect("clicked", self._on_delete_profile)
        header_box.append(self._delete_btn)

        self._save_btn = Gtk.Button(label="Save Pairing")
        self._save_btn.add_css_class("glass-pill-btn")
        self._save_btn.set_valign(Gtk.Align.CENTER)
        self._save_btn.set_tooltip_text("Save this Trainer <-> Game pairing")
        self._save_btn.connect("clicked", self._on_save_profile)
        header_box.append(self._save_btn)

        # Workspace Tab Switcher (Launcher | Settings)
        tabs_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        tabs_box.add_css_class("workspace-tabs")
        tabs_box.set_valign(Gtk.Align.CENTER)

        self._launcher_tab_btn = Gtk.ToggleButton()
        launcher_tab_content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        launcher_tab_content.append(Gtk.Image.new_from_icon_name("input-gaming-symbolic"))
        launcher_tab_content.append(Gtk.Label(label="Launcher"))
        self._launcher_tab_btn.set_child(launcher_tab_content)
        self._launcher_tab_btn.add_css_class("tab-btn")
        self._launcher_tab_btn.set_active(True)
        self._launcher_tab_btn.connect("toggled", self._on_tab_toggled, "launcher")
        tabs_box.append(self._launcher_tab_btn)

        self._settings_tab_btn = Gtk.ToggleButton()
        settings_tab_content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        settings_tab_content.append(Gtk.Image.new_from_icon_name("emblem-system-symbolic"))
        settings_tab_content.append(Gtk.Label(label="Settings"))
        self._settings_tab_btn.set_child(settings_tab_content)
        self._settings_tab_btn.add_css_class("tab-btn")
        self._settings_tab_btn.set_group(self._launcher_tab_btn)
        self._settings_tab_btn.connect("toggled", self._on_tab_toggled, "settings")
        tabs_box.append(self._settings_tab_btn)

        header_box.append(tabs_box)

        self._end_window_controls = Gtk.WindowControls.new(Gtk.PackType.END)
        self._end_window_controls.set_valign(Gtk.Align.CENTER)
        self._end_window_controls.connect(
            "notify::empty", lambda *_: self._sync_window_controls_visibility()
        )
        header_box.append(self._end_window_controls)

        self._fallback_close_btn = Gtk.Button(
            icon_name="window-close-symbolic", tooltip_text="Close Window"
        )
        self._fallback_close_btn.add_css_class("glass-icon-btn")
        self._fallback_close_btn.add_css_class("window-close-fallback-btn")
        self._fallback_close_btn.set_valign(Gtk.Align.CENTER)
        self._fallback_close_btn.set_visible(False)
        self._fallback_close_btn.connect("clicked", lambda *_: self.close())
        header_box.append(self._fallback_close_btn)

        drag_handle.set_child(header_box)
        workspace_card.append(drag_handle)

        # Workspace Stack: "launcher" tab and "settings" tab
        self._workspace_stack = Gtk.Stack()
        self._workspace_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._workspace_stack.set_transition_duration(150)
        self._workspace_stack.set_vexpand(True)

        launcher_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        launcher_page.set_vexpand(True)

        # Scrollable Preferences Content
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(820)
        clamp.set_tightening_threshold(600)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        main_box.set_margin_top(18)
        main_box.set_margin_bottom(24)
        main_box.set_margin_start(18)
        main_box.set_margin_end(18)

        # --- STEP 1: FLiNG Trainer Group ---
        trainer_group = Adw.PreferencesGroup(
            title="1. FLiNG Trainer",
            description="Select a trainer downloaded from flingtrainer.com (.exe, .zip, .rar, or .7z) — or drag &amp; drop it anywhere on this window.",
        )

        fling_link_btn = Gtk.LinkButton.new_with_label(
            "https://flingtrainer.com", "flingtrainer.com"
        )
        fling_link_btn.add_css_class("flat")
        trainer_group.set_header_suffix(fling_link_btn)

        self._trainer_row = Adw.ActionRow(
            title="No trainer selected",
            subtitle="Click Browse to pick a FLiNG .exe or archive from your computer",
        )
        self._trainer_row.add_prefix(Gtk.Image.new_from_icon_name("application-x-executable-symbolic"))

        trainer_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        trainer_btns.set_valign(Gtk.Align.CENTER)

        self._archive_exe_btn = Gtk.Button(
            icon_name="view-list-symbolic", tooltip_text="Choose another .exe inside archive"
        )
        self._archive_exe_btn.set_visible(False)
        self._archive_exe_btn.connect("clicked", self._on_pick_archive_exe)
        trainer_btns.append(self._archive_exe_btn)

        browse_trainer_btn = Gtk.Button(label="Browse…")
        browse_trainer_btn.add_css_class("suggested-action")
        browse_trainer_btn.connect("clicked", self._on_browse_trainer)
        trainer_btns.append(browse_trainer_btn)

        self._trainer_row.add_suffix(trainer_btns)
        trainer_group.add(self._trainer_row)

        # Metadata summary row (hidden until a trainer is loaded)
        self._trainer_meta_row = Adw.ActionRow(title="Detected Trainer Info")
        self._trainer_meta_row.set_visible(False)
        self._trainer_badges_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._trainer_badges_box.set_valign(Gtk.Align.CENTER)
        self._trainer_meta_row.add_suffix(self._trainer_badges_box)
        trainer_group.add(self._trainer_meta_row)

        main_box.append(trainer_group)

        # --- STEP 2: Corresponding Game Group ---
        game_group = Adw.PreferencesGroup(
            title="2. Corresponding Game",
            description="Choose the Steam game (Proton) or standalone Windows game (.exe) this trainer targets.",
        )

        # Auto-match suggestion banner row (shown when trainer matches an installed Steam game)
        self._suggestion_row = Adw.ActionRow(
            title="Suggested Steam Match",
            subtitle="",
        )
        self._suggestion_row.add_prefix(Gtk.Image.new_from_icon_name("starred-symbolic"))
        self._suggestion_row.set_visible(False)
        accept_match_btn = Gtk.Button(label="Use Match")
        accept_match_btn.set_valign(Gtk.Align.CENTER)
        accept_match_btn.add_css_class("suggested-action")
        accept_match_btn.connect("clicked", self._on_accept_suggested_game)
        self._suggestion_row.add_suffix(accept_match_btn)
        game_group.add(self._suggestion_row)

        self._game_row = Adw.ActionRow(
            title="No game selected",
            subtitle="Pick an installed Steam game or a custom Windows .exe",
        )
        self._game_row.add_prefix(Gtk.Image.new_from_icon_name("input-gaming-symbolic"))

        game_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        game_btns.set_valign(Gtk.Align.CENTER)

        pick_steam_btn = Gtk.Button(label="Steam Library…")
        pick_steam_btn.connect("clicked", self._on_pick_steam_game)
        game_btns.append(pick_steam_btn)

        pick_custom_btn = Gtk.Button(label="Custom .exe…")
        pick_custom_btn.connect("clicked", self._on_pick_custom_game)
        game_btns.append(pick_custom_btn)

        self._game_row.add_suffix(game_btns)
        game_group.add(self._game_row)

        self._prefix_status_row = Adw.ActionRow(title="Wine / Proton Prefix")
        self._prefix_status_row.set_visible(False)

        prefix_suffix = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        prefix_suffix.set_valign(Gtk.Align.CENTER)

        self._prefix_badge = Gtk.Label()
        self._prefix_badge.set_valign(Gtk.Align.CENTER)
        self._prefix_badge.add_css_class("pill-badge")
        prefix_suffix.append(self._prefix_badge)

        self._install_deps_btn = Gtk.Button(label="Install .NET Runtime")
        self._install_deps_btn.add_css_class("glass-pill-btn")
        self._install_deps_btn.set_tooltip_text(
            "Install dotnet48 + wininet + vcrun2019 into this game's prefix (fixes FLiNG trainers closing immediately with CoGetContextToken)"
        )
        self._install_deps_btn.connect("clicked", self._on_install_dependencies)
        prefix_suffix.append(self._install_deps_btn)

        self._prefix_status_row.add_suffix(prefix_suffix)
        game_group.add(self._prefix_status_row)

        main_box.append(game_group)

        # --- STEP 3: Linux Launch Settings ---
        options_group = Adw.PreferencesGroup(
            title="3. Linux Launch Settings",
            description="Both the game and FLiNG trainer run inside the exact same Wine/Proton prefix and wineserver.",
        )

        self._runner_row = Adw.ComboRow(title="Launch Backend")
        self._runner_row.connect("notify::selected", self._on_runner_changed)
        options_group.add(self._runner_row)

        self._proton_row = Adw.ComboRow(
            title="Proton Version",
            subtitle="Auto-detect uses the exact Proton configured for the game in Steam",
        )
        self._proton_row.connect("notify::selected", self._on_proton_changed)
        options_group.add(self._proton_row)

        self._delay_row = Adw.SpinRow.new_with_range(0, 60, 1)
        self._delay_row.set_title("Trainer Startup Delay (seconds)")
        self._delay_row.set_subtitle(
            "Wait after the game's Proton prefix starts before launching the trainer (0s = simultaneous for custom games)"
        )
        self._delay_row.set_value(5)
        self._delay_row.connect("notify::value", self._on_delay_changed)
        options_group.add(self._delay_row)

        self._autoclose_row = Adw.SwitchRow(
            title="Close Trainer When Game Exits",
            subtitle="Automatically terminate the FLiNG trainer after the game closes (off by default to avoid closing during game launchers)",
        )
        self._autoclose_row.set_active(False)
        self._autoclose_row.connect("notify::active", self._on_autoclose_changed)
        options_group.add(self._autoclose_row)

        # Advanced Expander
        adv_expander = Adw.ExpanderRow(
            title="Advanced &amp; Steam Launch Option",
            subtitle="Environment variables, container staging, and optional `fling-wrap %command%`",
        )

        self._env_row = Adw.EntryRow(title="Extra Env Vars (KEY=VAL, KEY2=VAL2)")
        self._env_row.connect("changed", self._on_env_changed)
        adv_expander.add_row(self._env_row)

        self._stage_home_row = Adw.SwitchRow(
            title="Stage Trainer Inside $HOME",
            subtitle="Copies trainers from external mounts into ~/.local/share/fling-launcher so Steam Pressure Vessel can always access them",
        )
        self._stage_home_row.set_active(True)
        self._stage_home_row.connect("notify::active", self._on_stage_changed)
        adv_expander.add_row(self._stage_home_row)

        self._bwrap_row = Adw.SwitchRow(
            title="Protontricks bwrap Container",
            subtitle="Only applies when using the Protontricks backend (usually keep OFF when attaching to a running Steam game)",
        )
        self._bwrap_row.set_active(False)
        self._bwrap_row.connect("notify::active", self._on_bwrap_changed)
        adv_expander.add_row(self._bwrap_row)

        self._steam_opt_row = Adw.ActionRow(
            title="Steam Launch Option (Optional)",
            subtitle="Paste `fling-wrap %command%` in Steam → Properties → Launch Options to also auto-launch this trainer from Steam itself",
        )
        copy_opt_btn = Gtk.Button(label="Copy Command")
        copy_opt_btn.set_valign(Gtk.Align.CENTER)
        copy_opt_btn.connect("clicked", self._on_copy_steam_launch_option)
        self._steam_opt_row.add_suffix(copy_opt_btn)
        adv_expander.add_row(self._steam_opt_row)

        options_group.add(adv_expander)
        main_box.append(options_group)

        # --- STEP 4: Collapsible Live Log ---
        log_group = Adw.PreferencesGroup()
        self._log_expander = Adw.ExpanderRow(
            title="Launch Log &amp; Diagnostics",
            subtitle="Live Proton / Wine output and process status",
        )
        log_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        log_actions.set_valign(Gtk.Align.CENTER)

        clear_log_btn = Gtk.Button(icon_name="edit-clear-symbolic", tooltip_text="Clear log")
        clear_log_btn.add_css_class("flat")
        clear_log_btn.connect("clicked", self._on_clear_log)
        log_actions.append(clear_log_btn)

        copy_log_btn = Gtk.Button(icon_name="edit-copy-symbolic", tooltip_text="Copy log")
        copy_log_btn.add_css_class("flat")
        copy_log_btn.connect("clicked", self._on_copy_log)
        log_actions.append(copy_log_btn)
        self._log_expander.add_suffix(log_actions)

        log_scroll = Gtk.ScrolledWindow()
        log_scroll.set_min_content_height(180)
        log_scroll.set_max_content_height(260)
        self._log_view = Gtk.TextView()
        self._log_view.set_editable(False)
        self._log_view.set_cursor_visible(False)
        self._log_view.set_monospace(True)
        self._log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._log_view.set_left_margin(10)
        self._log_view.set_right_margin(10)
        self._log_view.set_top_margin(8)
        self._log_view.set_bottom_margin(8)
        self._log_buffer = self._log_view.get_buffer()
        log_scroll.set_child(self._log_view)

        log_row = Adw.PreferencesRow()
        log_row.set_activatable(False)
        log_row.set_child(log_scroll)
        self._log_expander.add_row(log_row)

        log_group.add(self._log_expander)
        main_box.append(log_group)

        clamp.set_child(main_box)
        scrolled.set_child(clamp)
        launcher_page.append(scrolled)

        # --- Sticky Bottom Launch Bar ---
        bottom_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        bottom_bar.add_css_class("launch-bar")

        status_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status_box.set_hexpand(True)
        self._status_spinner = Gtk.Spinner()
        self._status_spinner.set_visible(False)
        status_box.append(self._status_spinner)

        self._status_label = Gtk.Label(label="Ready")
        self._status_label.set_xalign(0)
        self._status_label.set_ellipsize(3)  # Pango.EllipsizeMode.END
        self._status_label.add_css_class("dim-label")
        status_box.append(self._status_label)
        bottom_bar.append(status_box)

        self._stop_btn = Gtk.Button(label="Stop")
        self._stop_btn.add_css_class("destructive-action")
        self._stop_btn.add_css_class("pill")
        self._stop_btn.set_sensitive(False)
        self._stop_btn.connect("clicked", self._on_stop_clicked)
        bottom_bar.append(self._stop_btn)

        self._attach_btn = Gtk.Button(label="Trainer Only")
        self._attach_btn.add_css_class("glass-pill-btn")
        self._attach_btn.set_tooltip_text(
            "Launch just the FLiNG trainer inside the game's prefix (use when the game is already running)"
        )
        self._attach_btn.connect("clicked", self._on_launch_trainer_only)
        bottom_bar.append(self._attach_btn)

        self._launch_btn = Gtk.Button(label="Launch Game + Trainer")
        self._launch_btn.add_css_class("suggested-action")
        self._launch_btn.add_css_class("pill")
        self._launch_btn.connect("clicked", self._on_launch_both)
        bottom_bar.append(self._launch_btn)

        launcher_page.append(bottom_bar)
        self._workspace_stack.add_named(launcher_page, "launcher")
        self._workspace_stack.add_named(self._build_settings_page(), "settings")
        self._workspace_stack.set_visible_child_name("launcher")

        workspace_card.append(self._workspace_stack)
        self._shell_paned.set_end_child(workspace_card)

    def _build_settings_page(self) -> Gtk.Widget:
        """Build the Application Settings tab (Appearance, Defaults, Storage & About)."""
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(820)
        clamp.set_tightening_threshold(600)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        box.set_margin_top(18)
        box.set_margin_bottom(24)
        box.set_margin_start(18)
        box.set_margin_end(18)

        # --- Appearance Group ---
        appearance_group = Adw.PreferencesGroup(
            title="Appearance",
            description="Customize the color scheme and interface style. Changes take effect immediately.",
        )

        # Color Scheme (System | Light | Dark)
        scheme_row = Adw.ActionRow(
            title="Color Scheme",
            subtitle="Choose between following your desktop theme, Light mode, or Dark mode",
        )
        scheme_row.add_prefix(Gtk.Image.new_from_icon_name("weather-clear-night-symbolic"))

        scheme_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        scheme_box.add_css_class("linked")
        scheme_box.add_css_class("settings-segmented")
        scheme_box.set_valign(Gtk.Align.CENTER)

        self._scheme_buttons: dict[ColorScheme, Gtk.ToggleButton] = {}
        first_scheme_btn: Optional[Gtk.ToggleButton] = None
        for code, label in (("system", "System"), ("light", "Light"), ("dark", "Dark")):
            btn = Gtk.ToggleButton(label=label)
            btn.add_css_class("seg-btn")
            if first_scheme_btn is None:
                first_scheme_btn = btn
            else:
                btn.set_group(first_scheme_btn)
            btn.connect("toggled", self._on_color_scheme_toggled, code)
            scheme_box.append(btn)
            self._scheme_buttons[code] = btn  # type: ignore[index]

        scheme_row.add_suffix(scheme_box)
        appearance_group.add(scheme_row)

        # UI Style (Liquid Glass | Breeze)
        style_row = Adw.ActionRow(
            title="Interface Style",
            subtitle="Liquid Glass uses floating translucent cards; Breeze uses KDE-inspired flat surfaces, 1px hairline borders, and Breeze Blue accents",
        )
        style_row.add_prefix(Gtk.Image.new_from_icon_name("preferences-desktop-theme-symbolic"))

        style_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        style_box.add_css_class("linked")
        style_box.add_css_class("settings-segmented")
        style_box.set_valign(Gtk.Align.CENTER)

        self._style_buttons: dict[UiStyle, Gtk.ToggleButton] = {}
        first_style_btn: Optional[Gtk.ToggleButton] = None
        for code, label in (("liquid_glass", "Liquid Glass"), ("breeze", "Breeze")):
            btn = Gtk.ToggleButton(label=label)
            btn.add_css_class("seg-btn")
            if first_style_btn is None:
                first_style_btn = btn
            else:
                btn.set_group(first_style_btn)
            btn.connect("toggled", self._on_ui_style_toggled, code)
            style_box.append(btn)
            self._style_buttons[code] = btn  # type: ignore[index]

        style_row.add_suffix(style_box)
        appearance_group.add(style_row)

        self._window_controls_row = Adw.SwitchRow(
            title="Show Window Controls",
            subtitle="Display close/minimize/maximize buttons in the header bar (disable on tiling window managers if preferred; Ctrl+Q always quits)",
        )
        self._window_controls_row.connect("notify::active", self._on_window_controls_changed)
        appearance_group.add(self._window_controls_row)

        box.append(appearance_group)

        # --- Default Launch Settings Group ---
        defaults_group = Adw.PreferencesGroup(
            title="New Pairing Defaults",
            description="Default launch options applied whenever you create a new trainer pairing.",
        )

        self._default_delay_row = Adw.SpinRow.new_with_range(0, 60, 1)
        self._default_delay_row.set_title("Default Trainer Startup Delay (seconds)")
        self._default_delay_row.set_subtitle(
            "Seconds to wait after a game's Proton prefix starts before launching the trainer"
        )
        self._default_delay_row.connect("notify::value", self._on_default_delay_changed)
        defaults_group.add(self._default_delay_row)

        self._default_autoclose_row = Adw.SwitchRow(
            title="Close Trainer When Game Exits by Default",
            subtitle="Automatically enable trainer auto-close for newly created pairings",
        )
        self._default_autoclose_row.connect("notify::active", self._on_default_autoclose_changed)
        defaults_group.add(self._default_autoclose_row)

        self._default_stage_row = Adw.SwitchRow(
            title="Stage Trainers Inside $HOME by Default",
            subtitle="Copy trainers located outside $HOME into ~/.local/share/fling-launcher for Steam Pressure Vessel access",
        )
        self._default_stage_row.connect("notify::active", self._on_default_stage_changed)
        defaults_group.add(self._default_stage_row)

        box.append(defaults_group)

        # --- Storage & About Group ---
        storage_group = Adw.PreferencesGroup(
            title="Storage &amp; About",
            description="Local directories used for saved pairings, settings, extracted trainers, and launch logs.",
        )

        cfg_dir = get_config_dir()
        cfg_row = Adw.ActionRow(
            title="Configuration &amp; Pairings",
            subtitle=GLib.markup_escape_text(str(cfg_dir)),
        )
        open_cfg_btn = Gtk.Button(label="Open Folder")
        open_cfg_btn.set_valign(Gtk.Align.CENTER)
        open_cfg_btn.add_css_class("glass-pill-btn")
        open_cfg_btn.connect("clicked", lambda *_: self._open_directory(get_config_dir()))
        cfg_row.add_suffix(open_cfg_btn)
        storage_group.add(cfg_row)

        data_dir = get_data_dir()
        data_row = Adw.ActionRow(
            title="Extracted Trainers, Prefixes &amp; Logs",
            subtitle=GLib.markup_escape_text(str(data_dir)),
        )
        open_data_btn = Gtk.Button(label="Open Folder")
        open_data_btn.set_valign(Gtk.Align.CENTER)
        open_data_btn.add_css_class("glass-pill-btn")
        open_data_btn.connect("clicked", lambda *_: self._open_directory(get_data_dir()))
        data_row.add_suffix(open_data_btn)
        storage_group.add(data_row)

        about_row = Adw.ActionRow(
            title=APP_NAME,
            subtitle=f"Version {__version__} • Native GTK4 / Libadwaita Linux Launcher",
        )
        github_btn = Gtk.LinkButton.new_with_label(
            "https://github.com/yoururb/fling-launcher", "GitHub"
        )
        github_btn.set_valign(Gtk.Align.CENTER)
        github_btn.add_css_class("flat")
        about_row.add_suffix(github_btn)
        storage_group.add(about_row)

        box.append(storage_group)

        clamp.set_child(box)
        scrolled.set_child(clamp)
        return scrolled

    # ------------------------------------------------------------------
    # Tab Switching & Settings Handlers
    # ------------------------------------------------------------------
    def _switch_tab(self, tab_name: str) -> None:
        self._active_tab = tab_name
        self._workspace_stack.set_visible_child_name(tab_name)

        self._updating_ui = True
        try:
            self._launcher_tab_btn.set_active(tab_name == "launcher")
            self._settings_tab_btn.set_active(tab_name == "settings")
        finally:
            self._updating_ui = False

        if tab_name == "settings":
            self._workspace_subtitle_lbl.set_text("Application Settings")
            self._delete_btn.set_visible(False)
            self._save_btn.set_visible(False)
        else:
            p = self._active_profile
            display_title = p.game_name or p.trainer_detected_game or "New Pairing"
            self._workspace_subtitle_lbl.set_text(display_title)
            self._delete_btn.set_visible(self._store.get(p.id) is not None)
            self._save_btn.set_visible(True)

    def _on_tab_toggled(self, btn: Gtk.ToggleButton, tab_name: str) -> None:
        if self._updating_ui or not btn.get_active():
            return
        self._switch_tab(tab_name)

    def _sync_settings_ui(self) -> None:
        s = self._settings_store.settings
        self._updating_ui = True
        try:
            for code, btn in self._scheme_buttons.items():
                btn.set_active(code == s.color_scheme)
            for code, btn in self._style_buttons.items():
                btn.set_active(code == s.ui_style)
            self._window_controls_row.set_active(s.show_window_controls)
            self._default_delay_row.set_value(s.default_launch_delay_seconds)
            self._default_autoclose_row.set_active(s.default_auto_close_trainer)
            self._default_stage_row.set_active(s.default_stage_trainer_in_home)
        finally:
            self._updating_ui = False

    def _apply_and_save_settings(self) -> None:
        settings = self._settings_store.save()
        app = self.get_application()
        if app is not None and hasattr(app, "apply_settings"):
            app.apply_settings(settings)
        else:
            style_manager = Adw.StyleManager.get_default()
            self.apply_appearance(settings, is_dark=style_manager.get_dark())

    def _on_color_scheme_toggled(self, btn: Gtk.ToggleButton, scheme: ColorScheme) -> None:
        if self._updating_ui or not btn.get_active():
            return
        self._settings_store.settings.color_scheme = scheme
        self._apply_and_save_settings()

    def _on_ui_style_toggled(self, btn: Gtk.ToggleButton, ui_style: UiStyle) -> None:
        if self._updating_ui or not btn.get_active():
            return
        self._settings_store.settings.ui_style = ui_style
        self._apply_and_save_settings()

    def _on_window_controls_changed(self, row: Adw.SwitchRow, _pspec: object) -> None:
        if self._updating_ui:
            return
        self._settings_store.settings.show_window_controls = row.get_active()
        self._apply_and_save_settings()

    def _on_default_delay_changed(self, row: Adw.SpinRow, _pspec: object) -> None:
        if self._updating_ui:
            return
        self._settings_store.settings.default_launch_delay_seconds = int(row.get_value())
        self._settings_store.save()

    def _on_default_autoclose_changed(self, row: Adw.SwitchRow, _pspec: object) -> None:
        if self._updating_ui:
            return
        self._settings_store.settings.default_auto_close_trainer = row.get_active()
        self._settings_store.save()

    def _on_default_stage_changed(self, row: Adw.SwitchRow, _pspec: object) -> None:
        if self._updating_ui:
            return
        self._settings_store.settings.default_stage_trainer_in_home = row.get_active()
        self._settings_store.save()

    def _open_directory(self, path: Path) -> None:
        try:
            path.mkdir(parents=True, exist_ok=True)
            ctx = Gio.AppLaunchContext.new()
            orig_gtk_theme = get_original_gtk_theme()
            if orig_gtk_theme:
                ctx.setenv("GTK_THEME", orig_gtk_theme)
            Gio.AppInfo.launch_default_for_uri(path.as_uri(), ctx)
        except Exception as exc:
            self._toast(f"Could not open folder: {exc}")

    def _setup_drag_and_drop(self) -> None:
        drop_target = Gtk.DropTarget.new(Gio.File, Gdk.DragAction.COPY)
        drop_target.connect("drop", self._on_file_dropped)
        self.add_controller(drop_target)

    def _on_file_dropped(self, _target: Gtk.DropTarget, value: Gio.File, _x: float, _y: float) -> bool:
        if not isinstance(value, Gio.File):
            return False
        path_str = value.get_path()
        if not path_str:
            return False
        path = Path(path_str)
        if path.suffix.lower() not in SUPPORTED_TRAINER_EXTS:
            self._toast(f"Unsupported file: {path.name} (expected .exe, .zip, .rar, or .7z)")
            return False
        self._switch_tab("launcher")
        self._load_trainer_file(path)
        return True

    # ------------------------------------------------------------------
    # Data Refresh & UI Sync
    # ------------------------------------------------------------------
    def _toast(self, message: str) -> None:
        self._toast_overlay.add_toast(Adw.Toast.new(message))

    def _refresh_steam_data(self, silent: bool = False) -> None:
        steam_root = get_primary_steam_root()
        self._steam_games, self._protons, self._missing_libraries = discover_steam_games(steam_root)
        self._populate_proton_combo()
        if not silent:
            self._toast(
                f"Found {len(self._steam_games)} Steam game(s) and {len(self._protons)} Proton version(s)."
            )

    def _populate_runner_combo(self) -> None:
        self._updating_ui = True
        try:
            items = STEAM_RUNNERS if self._active_profile.game_kind == "steam" else CUSTOM_RUNNERS
            model = Gtk.StringList.new([label for _, label in items])
            self._runner_row.set_model(model)

            selected_idx = 0
            for idx, (code, _) in enumerate(items):
                if code == self._active_profile.runner:
                    selected_idx = idx
                    break
            else:
                self._active_profile.runner = items[0][0]  # type: ignore[assignment]
            self._runner_row.set_selected(selected_idx)
        finally:
            self._updating_ui = False

    def _populate_proton_combo(self) -> None:
        self._updating_ui = True
        try:
            labels = ["Auto-detect (Recommended)"]
            for p in self._protons:
                tag = "Custom" if p.is_custom else "Steam"
                labels.append(f"{p.name} ({tag})")
            self._proton_row.set_model(Gtk.StringList.new(labels))

            selected_idx = 0
            override = self._active_profile.proton_override.lower()
            if override:
                for idx, p in enumerate(self._protons, start=1):
                    if p.tool_id.lower() == override or p.name.lower() == override:
                        selected_idx = idx
                        break
            self._proton_row.set_selected(selected_idx)
        finally:
            self._updating_ui = False

    def _refresh_sidebar(self) -> None:
        while True:
            child = self._sidebar_list.get_first_child()
            if child is None:
                break
            self._sidebar_list.remove(child)

        query = self._profile_search.get_text().strip().lower()
        visible_profiles = [
            p
            for p in self._store.profiles
            if not query
            or query in (p.game_name or "").lower()
            or query in (p.name or "").lower()
            or query in (p.trainer_detected_game or "").lower()
        ]

        self._sidebar_empty.set_visible(len(self._store.profiles) == 0)
        count = len(self._store.profiles)
        self._pairings_count_lbl.set_text(
            "Saved setups" if count == 0 else f"{count} saved setup{'s' if count != 1 else ''}"
        )

        selected_row: Optional[Gtk.ListBoxRow] = None
        for profile in visible_profiles:
            row = Gtk.ListBoxRow()
            row.profile_id = profile.id  # type: ignore[attr-defined]

            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            hbox.set_margin_top(8)
            hbox.set_margin_bottom(8)
            hbox.set_margin_start(8)
            hbox.set_margin_end(8)

            icon = Gtk.Image.new_from_icon_name(
                "input-gaming-symbolic"
                if profile.game_kind == "steam"
                else "application-x-executable-symbolic"
            )
            hbox.append(icon)

            vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            vbox.set_hexpand(True)

            title_lbl = Gtk.Label(
                label=profile.game_name or profile.name or profile.trainer_detected_game or "Untitled Pairing"
            )
            title_lbl.set_xalign(0)
            title_lbl.set_ellipsize(3)
            title_lbl.add_css_class("heading")
            vbox.append(title_lbl)

            sub_parts = []
            if profile.trainer_cheat_count:
                sub_parts.append(f"+{profile.trainer_cheat_count} cheats")
            if profile.trainer_version:
                sub_parts.append(profile.trainer_version)
            if not sub_parts and profile.trainer_exe_path:
                sub_parts.append(Path(profile.trainer_exe_path).name)
            sub_lbl = Gtk.Label(label=" • ".join(sub_parts) or "No trainer yet")
            sub_lbl.set_xalign(0)
            sub_lbl.set_ellipsize(3)
            sub_lbl.add_css_class("dim-label")
            sub_lbl.add_css_class("caption")
            vbox.append(sub_lbl)

            hbox.append(vbox)
            row.set_child(hbox)
            self._sidebar_list.append(row)

            if profile.id == self._active_profile.id:
                selected_row = row

        if selected_row is not None:
            self._updating_ui = True
            self._sidebar_list.select_row(selected_row)
            self._updating_ui = False

    def _new_profile(self) -> None:
        s = self._settings_store.settings
        self._active_profile = LaunchProfile(
            launch_delay_seconds=s.default_launch_delay_seconds,
            auto_close_trainer=s.default_auto_close_trainer,
            stage_trainer_in_home=s.default_stage_trainer_in_home,
        )
        self._current_trainer_meta = None
        self._suggested_game = None
        self._updating_ui = True
        self._sidebar_list.unselect_all()
        self._updating_ui = False
        self._switch_tab("launcher")
        self._sync_ui_from_profile()

    def _load_profile(self, profile: LaunchProfile) -> None:
        self._active_profile = LaunchProfile.from_dict(profile.to_dict())
        self._current_trainer_meta = None
        self._suggested_game = None
        self._switch_tab("launcher")
        self._sync_ui_from_profile()

    def _sync_ui_from_profile(self) -> None:
        p = self._active_profile
        is_saved = self._store.get(p.id) is not None
        on_launcher = self._active_tab == "launcher"
        self._delete_btn.set_visible(is_saved and on_launcher)
        self._save_btn.set_visible(on_launcher)

        display_title = p.game_name or p.trainer_detected_game or "New Pairing"
        self._workspace_title_lbl.set_text(APP_NAME)
        if on_launcher:
            self._workspace_subtitle_lbl.set_text(display_title)

        # Trainer section
        if p.trainer_exe_path:
            exe = Path(p.trainer_exe_path)
            self._trainer_row.set_title(GLib.markup_escape_text(exe.name))
            src_info = p.trainer_source_path or p.trainer_exe_path
            if not exe.is_file():
                src_info = f"Missing file: {exe}"
            self._trainer_row.set_subtitle(GLib.markup_escape_text(src_info))

            # Badges
            while True:
                child = self._trainer_badges_box.get_first_child()
                if child is None:
                    break
                self._trainer_badges_box.remove(child)

            if p.trainer_detected_game:
                self._trainer_meta_row.set_subtitle(
                    GLib.markup_escape_text(f"Target game: {p.trainer_detected_game}")
                )
            else:
                self._trainer_meta_row.set_subtitle("")

            if p.trainer_version:
                lbl = Gtk.Label(label=p.trainer_version)
                lbl.add_css_class("pill-badge")
                self._trainer_badges_box.append(lbl)
            if p.trainer_cheat_count:
                lbl = Gtk.Label(label=f"Plus {p.trainer_cheat_count}")
                lbl.add_css_class("pill-badge")
                lbl.add_css_class("accent-badge")
                self._trainer_badges_box.append(lbl)

            self._trainer_meta_row.set_visible(
                bool(p.trainer_detected_game or p.trainer_version or p.trainer_cheat_count)
            )
        else:
            self._trainer_row.set_title("No trainer selected")
            self._trainer_row.set_subtitle(
                "Click Browse to pick a FLiNG .exe or .zip/.rar/.7z archive from your computer"
            )
            self._trainer_meta_row.set_visible(False)

        multi_exes = (
            self._current_trainer_meta is not None
            and len(self._current_trainer_meta.available_exes) > 1
        )
        self._archive_exe_btn.set_visible(multi_exes)

        # Suggestion row
        if self._suggested_game and not p.game_name:
            self._suggestion_row.set_title(
                GLib.markup_escape_text(f"Matched Steam Game: {self._suggested_game.name}")
            )
            self._suggestion_row.set_subtitle(
                GLib.markup_escape_text(self._suggested_game.display_subtitle)
            )
            self._suggestion_row.set_visible(True)
        else:
            self._suggestion_row.set_visible(False)

        # Game section
        if p.game_kind == "steam" and p.steam_appid:
            self._game_row.set_title(GLib.markup_escape_text(p.game_name or f"AppID {p.steam_appid}"))
            self._game_row.set_subtitle(
                GLib.markup_escape_text(f"Steam Game • AppID {p.steam_appid}")
            )
            compat = Path(p.steam_compatdata_path) if p.steam_compatdata_path else None
            pfx_path = (compat / "pfx") if compat else None
            pfx_ok = bool(pfx_path and pfx_path.is_dir())
            dotnet_ok = check_prefix_has_dotnet(pfx_path) if pfx_ok else False
            self._prefix_status_row.set_visible(True)
            self._prefix_status_row.set_subtitle(
                GLib.markup_escape_text(str(pfx_path) if pfx_path else "Auto-resolved on launch")
            )
            self._prefix_badge.remove_css_class("match-badge")
            self._prefix_badge.remove_css_class("warn-badge")
            if pfx_ok and dotnet_ok:
                self._prefix_badge.set_label("Prefix + .NET Ready")
                self._prefix_badge.add_css_class("match-badge")
                self._install_deps_btn.set_label("Reinstall .NET")
            elif pfx_ok:
                self._prefix_badge.set_label("Missing .NET 4.8")
                self._prefix_badge.add_css_class("warn-badge")
                self._install_deps_btn.set_label("Install .NET Runtime")
            else:
                self._prefix_badge.set_label("Not Initialized Yet")
                self._prefix_badge.add_css_class("warn-badge")
                self._install_deps_btn.set_label("Install .NET Runtime")
            self._install_deps_btn.set_visible(pfx_ok)
        elif p.game_kind == "custom" and p.custom_game_exe:
            self._game_row.set_title(GLib.markup_escape_text(p.game_name or Path(p.custom_game_exe).stem))
            self._game_row.set_subtitle(GLib.markup_escape_text(f"Custom .exe • {p.custom_game_exe}"))
            self._prefix_status_row.set_visible(True)
            if p.custom_prefix_path:
                pfx_display = p.custom_prefix_path
            elif p.runner == "wine":
                pfx_display = f"Default Wine prefix ({resolve_default_wine_prefix()})"
            else:
                pfx_display = f"Auto prefix ({get_prefixes_dir() / f'custom-{p.id}'})"
            self._prefix_status_row.set_subtitle(GLib.markup_escape_text(pfx_display))
            self._prefix_badge.set_label("Shared Prefix")
            self._prefix_badge.remove_css_class("warn-badge")
            self._prefix_badge.add_css_class("match-badge")
            self._install_deps_btn.set_label("Install .NET Runtime")
            self._install_deps_btn.set_visible(True)
        else:
            self._game_row.set_title("No game selected")
            self._game_row.set_subtitle("Pick an installed Steam game or a custom Windows .exe")
            self._prefix_status_row.set_visible(False)

        # Options
        self._populate_runner_combo()
        self._populate_proton_combo()
        self._updating_ui = True
        try:
            self._delay_row.set_value(p.launch_delay_seconds)
            self._autoclose_row.set_active(p.auto_close_trainer)
            self._env_row.set_text(_format_extra_env(p.extra_env))
            self._stage_home_row.set_active(p.stage_trainer_in_home)
            self._bwrap_row.set_active(p.use_bwrap)
            self._bwrap_row.set_visible(p.game_kind == "steam" and p.runner == "protontricks")
            self._proton_row.set_visible(p.runner != "wine")
            self._steam_opt_row.set_visible(p.game_kind == "steam")
        finally:
            self._updating_ui = False

        self._update_launch_buttons()

    def _update_launch_buttons(self) -> None:
        p = self._active_profile
        has_trainer = bool(p.trainer_exe_path and Path(p.trainer_exe_path).is_file())
        has_game = bool(
            (p.game_kind == "steam" and p.steam_appid)
            or (p.game_kind == "custom" and p.custom_game_exe)
        )
        trainer_exe = self._active_profile.trainer_exe_path
        trainer_running_externally = bool(
            trainer_exe and is_trainer_already_active(Path(trainer_exe))[0]
        )
        running = (self._session is not None and self._session.is_active) or (
            self._deps_session is not None and self._deps_session.is_active
        )

        self._launch_btn.set_sensitive(has_trainer and has_game and not running)
        self._attach_btn.set_sensitive(has_trainer and has_game and not running)
        self._install_deps_btn.set_sensitive(has_game and not running)
        self._stop_btn.set_sensitive(running or trainer_running_externally)

    # ------------------------------------------------------------------
    # Handlers: Trainer & Game Selection
    # ------------------------------------------------------------------
    def _on_sidebar_row_selected(
        self, _listbox: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]
    ) -> None:
        if self._updating_ui or row is None:
            return
        profile_id = getattr(row, "profile_id", None)
        if profile_id:
            profile = self._store.get(profile_id)
            if profile:
                self._load_profile(profile)

    def _on_browse_trainer(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileDialog(title="Select FLiNG Trainer (.exe, .zip, .rar, .7z)")
        flt = Gtk.FileFilter()
        flt.set_name("FLiNG Trainers (*.exe, *.zip, *.rar, *.7z)")
        for pat in ("*.exe", "*.EXE", "*.zip", "*.ZIP", "*.rar", "*.RAR", "*.7z", "*.7Z"):
            flt.add_pattern(pat)
        all_flt = Gtk.FileFilter()
        all_flt.set_name("All Files")
        all_flt.add_pattern("*")
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(flt)
        store.append(all_flt)
        dialog.set_filters(store)

        downloads = resolve_downloads_dir(
            GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
        )
        if downloads is not None:
            dialog.set_initial_folder(Gio.File.new_for_path(str(downloads)))

        def on_done(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                gfile = dlg.open_finish(res)
            except GLib.Error:
                return
            if gfile and gfile.get_path():
                self._load_trainer_file(Path(gfile.get_path()))

        dialog.open(self, None, on_done)

    def _load_trainer_file(self, path: Path) -> None:
        try:
            meta = inspect_trainer_path(
                path, stage_outside_home=self._active_profile.stage_trainer_in_home
            )
        except Exception as exc:
            self._toast(f"Failed to load trainer: {exc}")
            self._append_log(f"[trainer] Error loading {path}: {exc}")
            return

        self._current_trainer_meta = meta
        p = self._active_profile
        p.trainer_source_path = str(meta.source_path)
        p.trainer_exe_path = str(meta.exe_path)
        p.trainer_detected_game = meta.detected_game
        p.trainer_version = meta.version or ""
        p.trainer_cheat_count = meta.cheat_count
        if not p.name:
            p.name = meta.detected_game

        # Auto-suggest matching installed Steam game if none chosen yet
        self._suggested_game = None
        if meta.detected_game and self._steam_games:
            matches = find_best_matching_games(meta.detected_game, self._steam_games)
            if matches:
                best_game, score = matches[0]
                if not p.game_name and score >= 0.85:
                    # High-confidence match: select automatically & notify
                    self._apply_steam_game(best_game)
                    self._toast(f"Auto-matched Steam game: {best_game.name}")
                elif not p.game_name:
                    self._suggested_game = best_game

        if len(meta.available_exes) > 1:
            self._toast(
                f"Extracted {len(meta.available_exes)} executables — selected {meta.exe_path.name}"
            )
        elif meta.extracted_dir:
            self._toast(f"Extracted trainer: {meta.exe_path.name}")

        self._sync_ui_from_profile()

    def _on_pick_archive_exe(self, _btn: Gtk.Button) -> None:
        if not self._current_trainer_meta:
            return

        def on_pick(exe: Path) -> None:
            self._active_profile.trainer_exe_path = str(exe)
            self._sync_ui_from_profile()

        dlg = ArchiveExePickerDialog(
            exes=self._current_trainer_meta.available_exes,
            current=Path(self._active_profile.trainer_exe_path),
            on_select=on_pick,
        )
        dlg.present(self)

    def _apply_steam_game(self, game: SteamGame) -> None:
        p = self._active_profile
        p.game_kind = "steam"
        p.game_name = game.name
        p.name = game.name
        p.steam_appid = game.appid
        p.steam_library_path = str(game.library_path)
        p.steam_compatdata_path = str(game.compatdata_path) if game.compatdata_path else ""
        if p.runner not in ("proton_runinprefix", "protontricks"):
            p.runner = "proton_runinprefix"
        self._suggested_game = None

    def _on_accept_suggested_game(self, _btn: Gtk.Button) -> None:
        if self._suggested_game:
            self._apply_steam_game(self._suggested_game)
            self._sync_ui_from_profile()

    def _on_pick_steam_game(self, _btn: Gtk.Button) -> None:
        if not self._steam_games:
            self._refresh_steam_data(silent=True)

        def on_select(game: SteamGame) -> None:
            self._apply_steam_game(game)
            self._sync_ui_from_profile()

        dlg = SteamGamePickerDialog(
            games=self._steam_games,
            detected_game=self._active_profile.trainer_detected_game,
            missing_libraries=self._missing_libraries,
            on_select=on_select,
        )
        dlg.present(self)

    def _on_pick_custom_game(self, _btn: Gtk.Button) -> None:
        p = self._active_profile

        def on_confirm(name: str, exe: str, prefix: str, args: str) -> None:
            p.game_kind = "custom"
            p.game_name = name
            p.name = name
            p.custom_game_exe = exe
            p.custom_prefix_path = prefix
            p.custom_game_args = args
            p.steam_appid = None
            if p.runner not in ("proton_direct", "umu", "wine"):
                p.runner = "proton_direct" if self._protons else "wine"
            self._suggested_game = None
            self._sync_ui_from_profile()

        dlg = CustomGameDialog(
            parent_window=self,
            initial_name=p.game_name if p.game_kind == "custom" else p.trainer_detected_game,
            initial_exe=p.custom_game_exe,
            initial_prefix=p.custom_prefix_path,
            initial_args=p.custom_game_args,
            on_confirm=on_confirm,
        )
        dlg.present(self)

    # ------------------------------------------------------------------
    # Handlers: Options & Persistence
    # ------------------------------------------------------------------
    def _on_runner_changed(self, row: Adw.ComboRow, _pspec: object) -> None:
        if self._updating_ui:
            return
        idx = row.get_selected()
        items = STEAM_RUNNERS if self._active_profile.game_kind == "steam" else CUSTOM_RUNNERS
        if 0 <= idx < len(items):
            self._active_profile.runner = items[idx][0]  # type: ignore[assignment]
            self._bwrap_row.set_visible(
                self._active_profile.game_kind == "steam"
                and self._active_profile.runner == "protontricks"
            )
            self._proton_row.set_visible(self._active_profile.runner != "wine")
            if self._active_profile.game_kind == "custom" and self._active_profile.custom_game_exe:
                p = self._active_profile
                if p.custom_prefix_path:
                    pfx_display = p.custom_prefix_path
                elif p.runner == "wine":
                    pfx_display = f"Default Wine prefix ({resolve_default_wine_prefix()})"
                else:
                    pfx_display = f"Auto prefix ({get_prefixes_dir() / f'custom-{p.id}'})"
                self._prefix_status_row.set_subtitle(GLib.markup_escape_text(pfx_display))

    def _on_proton_changed(self, row: Adw.ComboRow, _pspec: object) -> None:
        if self._updating_ui:
            return
        idx = row.get_selected()
        if idx == 0 or idx > len(self._protons):
            self._active_profile.proton_override = ""
        else:
            self._active_profile.proton_override = self._protons[idx - 1].tool_id

    def _on_delay_changed(self, row: Adw.SpinRow, _pspec: object) -> None:
        if not self._updating_ui:
            self._active_profile.launch_delay_seconds = int(row.get_value())

    def _on_autoclose_changed(self, row: Adw.SwitchRow, _pspec: object) -> None:
        if not self._updating_ui:
            self._active_profile.auto_close_trainer = row.get_active()

    def _on_stage_changed(self, row: Adw.SwitchRow, _pspec: object) -> None:
        if not self._updating_ui:
            self._active_profile.stage_trainer_in_home = row.get_active()

    def _on_bwrap_changed(self, row: Adw.SwitchRow, _pspec: object) -> None:
        if not self._updating_ui:
            self._active_profile.use_bwrap = row.get_active()

    def _on_env_changed(self, row: Adw.EntryRow) -> None:
        if not self._updating_ui:
            self._active_profile.extra_env = _parse_extra_env(row.get_text())

    def _on_save_profile(self, _btn: Optional[Gtk.Button] = None) -> None:
        p = self._active_profile
        if not p.trainer_exe_path and not p.game_name:
            self._toast("Select a trainer and a game before saving.")
            return
        if not p.name:
            p.name = p.game_name or p.trainer_detected_game or "Pairing"
        self._store.upsert(LaunchProfile.from_dict(p.to_dict()))
        self._refresh_sidebar()
        self._delete_btn.set_visible(True)
        if _btn is not None:
            self._toast(f"Saved pairing: {p.name}")

    def _on_delete_profile(self, _btn: Gtk.Button) -> None:
        pid = self._active_profile.id
        name = self._active_profile.game_name or self._active_profile.name or "pairing"
        if self._store.delete(pid):
            self._toast(f"Deleted {name}")
            self._refresh_sidebar()
            if self._store.profiles:
                self._load_profile(self._store.profiles[0])
            else:
                self._new_profile()

    def _on_copy_steam_launch_option(self, _btn: Gtk.Button) -> None:
        # Ensure profile is saved so fling-wrap can look it up by SteamAppId
        self._on_save_profile(None)
        wrap_bin = shutil.which("fling-wrap") or str(get_default_bin_dir() / "fling-wrap")
        cmd_str = f"{wrap_bin} %command%" if wrap_bin.startswith("/") else "fling-wrap %command%"
        display = Gdk.Display.get_default()
        if display:
            display.get_clipboard().set(cmd_str)
        self._toast(f"Copied & saved pairing! Paste `{cmd_str}` into Steam Launch Options.")

    # ------------------------------------------------------------------
    # Handlers: Launch & Live Log
    # ------------------------------------------------------------------
    def _append_log(self, text: str) -> None:
        end_iter = self._log_buffer.get_end_iter()
        self._log_buffer.insert(end_iter, text + "\n")
        mark = self._log_buffer.create_mark(None, self._log_buffer.get_end_iter(), False)
        self._log_view.scroll_to_mark(mark, 0.0, False, 0.0, 0.0)

    def _on_clear_log(self, _btn: Gtk.Button) -> None:
        self._log_buffer.set_text("")

    def _on_copy_log(self, _btn: Gtk.Button) -> None:
        start = self._log_buffer.get_start_iter()
        end = self._log_buffer.get_end_iter()
        text = self._log_buffer.get_text(start, end, False)
        display = Gdk.Display.get_default()
        if display:
            display.get_clipboard().set(text)
        self._toast("Copied launch log to clipboard.")

    def _start_launch(self, trainer_only: bool) -> None:
        # Block immediately if an instance of this trainer is already launching or running
        trainer_path_str = self._active_profile.trainer_exe_path
        if trainer_path_str:
            active, pids = is_trainer_already_active(Path(trainer_path_str))
            if active:
                pid_info = f" (PID {', '.join(map(str, pids))})" if pids else ""
                msg = f"Trainer is already running{pid_info} — blocked duplicate launch."
                self._toast(msg)
                self._append_log(f"[guard] {msg}")
                self._handle_session_state("blocked", "Trainer already running")
                return

        # Auto-save pairing on launch so it's ready next time
        self._on_save_profile(None)
        self._log_buffer.set_text("")
        self._log_expander.set_expanded(True)

        profile_copy = LaunchProfile.from_dict(self._active_profile.to_dict())

        def on_log(line: str) -> None:
            GLib.idle_add(self._append_log, line)

        def on_state(code: str, msg: str) -> None:
            GLib.idle_add(self._handle_session_state, code, msg)

        self._session = LaunchSession(profile_copy, on_log=on_log, on_state=on_state)
        self._handle_session_state("launching_game", "Starting…")
        self._session.start(trainer_only=trainer_only)

    def _handle_session_state(self, code: str, message: str) -> None:
        self._status_label.set_text(message)
        busy = code in ("launching_game", "waiting_prefix", "waiting_delay", "running")
        self._status_spinner.set_visible(busy)
        if busy:
            self._status_spinner.start()
        else:
            self._status_spinner.stop()

        self._status_label.remove_css_class("error")
        self._status_label.remove_css_class("success")
        if code == "error":
            self._status_label.add_css_class("error")
            self._toast(f"Launch error: {message}")
        elif code == "blocked":
            self._status_label.add_css_class("success")
            self._toast(message)
        elif code == "running":
            self._status_label.add_css_class("success")

        self._update_launch_buttons()

    def _on_launch_both(self, _btn: Gtk.Button) -> None:
        self._start_launch(trainer_only=False)

    def _on_launch_trainer_only(self, _btn: Gtk.Button) -> None:
        self._start_launch(trainer_only=True)

    def _on_install_dependencies(self, _btn: Gtk.Button) -> None:
        self._on_save_profile(None)
        self._log_buffer.set_text("")
        self._log_expander.set_expanded(True)

        profile_copy = LaunchProfile.from_dict(self._active_profile.to_dict())

        def on_log(line: str) -> None:
            GLib.idle_add(self._append_log, line)

        def on_state(code: str, msg: str) -> None:
            GLib.idle_add(self._handle_session_state, code, msg)

        def on_finished(ok: bool) -> None:
            def finish_ui() -> None:
                self._sync_ui_from_profile()
                if ok:
                    self._toast(".NET 4.8 + wininet + vcrun2019 installed!")

            GLib.idle_add(finish_ui)

        self._deps_session = DependencyInstallSession(
            profile_copy, on_log=on_log, on_state=on_state, on_finished=on_finished
        )
        self._handle_session_state("running", "Installing .NET runtime…")
        self._deps_session.start()

    def _on_stop_clicked(self, _btn: Gtk.Button) -> None:
        if self._session:
            self._session.stop()
        if self._deps_session:
            self._deps_session.stop()
        trainer_exe = self._active_profile.trainer_exe_path
        if trainer_exe:
            import os
            import signal
            from ..runner import find_running_trainer_pids

            for pid in find_running_trainer_pids(Path(trainer_exe)):
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
        self._handle_session_state("idle", "Stopped")
