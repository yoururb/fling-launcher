"""Centralized XDG Base Directory path resolution and subprocess environment helpers."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping, Optional

APP_DIR_NAME = "fling-launcher"

# Preserves a desktop GTK_THEME cleared only for this app's GTK4/Libadwaita UI
# so child processes (e.g. file managers, Steam, Wine, external tools) keep the
# user's original environment.
_ORIGINAL_GTK_THEME: Optional[str] = None


def register_original_gtk_theme(value: Optional[str]) -> None:
    """Record the original GTK_THEME before clearing it for Libadwaita theme control."""
    global _ORIGINAL_GTK_THEME
    _ORIGINAL_GTK_THEME = value if value else None


def get_original_gtk_theme() -> Optional[str]:
    """Return the recorded original GTK_THEME if one was cleared for the GUI."""
    return _ORIGINAL_GTK_THEME


def build_subprocess_env(base_env: Optional[Mapping[str, str]] = None) -> dict[str, str]:
    """Return a subprocess environment dict restoring any GTK_THEME cleared for our GUI."""
    env = dict(os.environ if base_env is None else base_env)
    if _ORIGINAL_GTK_THEME is not None and "GTK_THEME" not in env:
        env["GTK_THEME"] = _ORIGINAL_GTK_THEME
    return env


def _xdg_base_dir(
    env_var: str,
    fallback_rel: str,
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    """Resolve an XDG base directory per the XDG Base Directory Specification."""
    env_map = os.environ if env is None else env
    home_dir = Path.home() if home is None else home
    raw = env_map.get(env_var, "").strip()
    if raw and os.path.isabs(raw):
        return Path(raw)
    return home_dir / fallback_rel


def _resolve_app_dir(
    env_var: str,
    fallback_rel: str,
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    """Resolve an app directory under XDG, keeping existing legacy data accessible.

    If a custom XDG directory is configured and does not yet contain a
    `fling-launcher` directory, but the legacy `~/.config/fling-launcher` or
    `~/.local/share/fling-launcher` directory already exists from an earlier
    installation, continue using the existing directory instead of silently
    stranding user data in an inaccessible location.
    """
    home_dir = Path.home() if home is None else home
    xdg_dir = _xdg_base_dir(env_var, fallback_rel, env=env, home=home_dir) / APP_DIR_NAME
    legacy_dir = home_dir / fallback_rel / APP_DIR_NAME
    try:
        if xdg_dir != legacy_dir and not xdg_dir.exists() and legacy_dir.exists():
            return legacy_dir
    except OSError:
        pass
    return xdg_dir


def get_config_dir(
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    """Return the application configuration directory (respects XDG_CONFIG_HOME)."""
    return _resolve_app_dir("XDG_CONFIG_HOME", ".config", env=env, home=home)


def get_data_dir(
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    """Return the application data directory (respects XDG_DATA_HOME)."""
    return _resolve_app_dir("XDG_DATA_HOME", ".local/share", env=env, home=home)


def get_profiles_file(
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    return get_config_dir(env=env, home=home) / "profiles.json"


def get_settings_file(
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    return get_config_dir(env=env, home=home) / "settings.json"


def get_trainers_cache_dir(
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    return get_data_dir(env=env, home=home) / "trainers"


def get_prefixes_dir(
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    return get_data_dir(env=env, home=home) / "prefixes"


def get_last_launch_log(
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    return get_data_dir(env=env, home=home) / "last_launch.log"


def get_default_bin_dir(home: Optional[Path] = None) -> Path:
    """Return the standard user executable directory (`~/.local/bin`)."""
    return (Path.home() if home is None else home) / ".local" / "bin"


def resolve_default_wine_prefix(
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    """Return the default system Wine prefix, honoring WINEPREFIX if set."""
    env_map = os.environ if env is None else env
    raw = env_map.get("WINEPREFIX", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return (Path.home() if home is None else home) / ".wine"


def resolve_downloads_dir(
    special_dir: Optional[str] = None,
    home: Optional[Path] = None,
) -> Optional[Path]:
    """Resolve the user's Downloads directory with localization support and safe fallback."""
    home_dir = Path.home() if home is None else home
    candidates: list[Path] = []
    if special_dir and special_dir.strip():
        candidates.append(Path(special_dir).expanduser())
    candidates.append(home_dir / "Downloads")
    candidates.append(home_dir)

    for candidate in candidates:
        try:
            if candidate.is_dir():
                return candidate
        except OSError:
            continue
    return None
