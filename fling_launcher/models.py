"""Core data models for FLiNG Launcher."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Optional
import uuid


GameKind = Literal["steam", "custom"]
RunnerKind = Literal["proton_runinprefix", "protontricks", "proton_direct", "umu", "wine"]
ColorScheme = Literal["system", "light", "dark"]
UiStyle = Literal["liquid_glass", "breeze"]

VALID_COLOR_SCHEMES: tuple[ColorScheme, ...] = ("system", "light", "dark")
VALID_UI_STYLES: tuple[UiStyle, ...] = ("liquid_glass", "breeze")


@dataclass
class ProtonInstallation:
    """An installed Proton or GE-Proton compatibility tool."""

    name: str
    tool_id: str
    path: Path
    proton_script: Path
    is_custom: bool = False  # True if in compatibilitytools.d (e.g. GE-Proton)

    @property
    def dist_dir(self) -> Optional[Path]:
        for sub in ("files", "dist"):
            candidate = self.path / sub
            if candidate.is_dir():
                return candidate
        return None

    @property
    def wine_bin(self) -> Optional[Path]:
        dist = self.dist_dir
        if not dist:
            return None
        for name in ("wine64", "wine"):
            candidate = dist / "bin" / name
            if candidate.is_file():
                return candidate
        return None


@dataclass
class SteamGame:
    """A Steam or Non-Steam shortcut game discovered on the system."""

    appid: int
    name: str
    library_path: Path
    install_dir: Optional[Path] = None
    compatdata_path: Optional[Path] = None
    proton_tool_id: Optional[str] = None
    proton_path: Optional[Path] = None
    is_shortcut: bool = False
    shortcut_exe: Optional[str] = None
    header_image: Optional[Path] = None

    @property
    def prefix_path(self) -> Optional[Path]:
        if self.compatdata_path is None:
            return None
        pfx = self.compatdata_path / "pfx"
        return pfx if pfx.is_dir() else None

    @property
    def has_prefix(self) -> bool:
        return self.prefix_path is not None

    @property
    def display_subtitle(self) -> str:
        parts = [f"Steam AppID {self.appid}"]
        if self.is_shortcut:
            parts = [f"Non-Steam Shortcut ({self.appid})"]
        if self.has_prefix:
            parts.append("Proton prefix ready")
        else:
            parts.append("No Proton prefix yet")
        return " • ".join(parts)


@dataclass
class TrainerMetadata:
    """Parsed metadata from a FLiNG trainer filename / archive."""

    source_path: Path
    exe_path: Path
    display_name: str
    detected_game: str
    version: Optional[str] = None
    cheat_count: Optional[int] = None
    extracted_dir: Optional[Path] = None
    available_exes: list[Path] = field(default_factory=list)


@dataclass
class LaunchProfile:
    """A saved Trainer <-> Game pairing and its Linux launch settings."""

    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = ""

    # Trainer info
    trainer_source_path: str = ""
    trainer_exe_path: str = ""
    trainer_detected_game: str = ""
    trainer_version: str = ""
    trainer_cheat_count: Optional[int] = None

    # Game info
    game_kind: GameKind = "steam"
    game_name: str = ""

    # Steam game fields
    steam_appid: Optional[int] = None
    steam_library_path: str = ""
    steam_compatdata_path: str = ""

    # Custom / Non-Steam game fields
    custom_game_exe: str = ""
    custom_game_args: str = ""
    custom_prefix_path: str = ""
    custom_working_dir: str = ""

    # Launch configuration
    runner: RunnerKind = "proton_runinprefix"
    proton_override: str = ""  # Empty = auto-detect
    launch_delay_seconds: int = 5
    auto_close_trainer: bool = False
    use_bwrap: bool = False
    stage_trainer_in_home: bool = True
    extra_env: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "trainer_source_path": self.trainer_source_path,
            "trainer_exe_path": self.trainer_exe_path,
            "trainer_detected_game": self.trainer_detected_game,
            "trainer_version": self.trainer_version,
            "trainer_cheat_count": self.trainer_cheat_count,
            "game_kind": self.game_kind,
            "game_name": self.game_name,
            "steam_appid": self.steam_appid,
            "steam_library_path": self.steam_library_path,
            "steam_compatdata_path": self.steam_compatdata_path,
            "custom_game_exe": self.custom_game_exe,
            "custom_game_args": self.custom_game_args,
            "custom_prefix_path": self.custom_prefix_path,
            "custom_working_dir": self.custom_working_dir,
            "runner": self.runner,
            "proton_override": self.proton_override,
            "launch_delay_seconds": self.launch_delay_seconds,
            "auto_close_trainer": self.auto_close_trainer,
            "use_bwrap": self.use_bwrap,
            "stage_trainer_in_home": self.stage_trainer_in_home,
            "extra_env": dict(self.extra_env),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "LaunchProfile":
        return cls(
            id=str(data.get("id") or str(uuid.uuid4())[:8]),
            name=str(data.get("name", "")),
            trainer_source_path=str(data.get("trainer_source_path", "")),
            trainer_exe_path=str(data.get("trainer_exe_path", "")),
            trainer_detected_game=str(data.get("trainer_detected_game", "")),
            trainer_version=str(data.get("trainer_version", "")),
            trainer_cheat_count=data.get("trainer_cheat_count"),
            game_kind=data.get("game_kind", "steam"),
            game_name=str(data.get("game_name", "")),
            steam_appid=data.get("steam_appid"),
            steam_library_path=str(data.get("steam_library_path", "")),
            steam_compatdata_path=str(data.get("steam_compatdata_path", "")),
            custom_game_exe=str(data.get("custom_game_exe", "")),
            custom_game_args=str(data.get("custom_game_args", "")),
            custom_prefix_path=str(data.get("custom_prefix_path", "")),
            custom_working_dir=str(data.get("custom_working_dir", "")),
            runner=data.get("runner", "proton_runinprefix"),
            proton_override=str(data.get("proton_override", "")),
            launch_delay_seconds=int(data.get("launch_delay_seconds", 5)),
            auto_close_trainer=bool(data.get("auto_close_trainer", False)),
            use_bwrap=bool(data.get("use_bwrap", False)),
            stage_trainer_in_home=bool(data.get("stage_trainer_in_home", True)),
            extra_env=dict(data.get("extra_env") or {}),
        )


@dataclass
class AppSettings:
    """Persistent application-wide UI and launch default settings."""

    color_scheme: ColorScheme = "system"
    ui_style: UiStyle = "liquid_glass"
    show_window_controls: bool = True
    default_launch_delay_seconds: int = 5
    default_auto_close_trainer: bool = False
    default_stage_trainer_in_home: bool = True

    def to_dict(self) -> dict:
        return {
            "color_scheme": self.color_scheme,
            "ui_style": self.ui_style,
            "show_window_controls": self.show_window_controls,
            "default_launch_delay_seconds": self.default_launch_delay_seconds,
            "default_auto_close_trainer": self.default_auto_close_trainer,
            "default_stage_trainer_in_home": self.default_stage_trainer_in_home,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "AppSettings":
        raw_scheme = str(data.get("color_scheme", "system")).lower()
        color_scheme: ColorScheme = (
            raw_scheme if raw_scheme in VALID_COLOR_SCHEMES else "system"  # type: ignore[assignment]
        )
        raw_style = str(data.get("ui_style", "liquid_glass")).lower()
        ui_style: UiStyle = (
            raw_style if raw_style in VALID_UI_STYLES else "liquid_glass"  # type: ignore[assignment]
        )
        try:
            delay = int(data.get("default_launch_delay_seconds", 5))
        except (TypeError, ValueError):
            delay = 5
        delay = max(0, min(60, delay))

        return cls(
            color_scheme=color_scheme,
            ui_style=ui_style,
            show_window_controls=bool(data.get("show_window_controls", True)),
            default_launch_delay_seconds=delay,
            default_auto_close_trainer=bool(data.get("default_auto_close_trainer", False)),
            default_stage_trainer_in_home=bool(data.get("default_stage_trainer_in_home", True)),
        )
