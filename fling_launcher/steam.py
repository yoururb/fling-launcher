"""Steam library, Non-Steam shortcut, compatdata, and Proton auto-discovery."""

from __future__ import annotations

import binascii
import os
import re
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from .models import ProtonInstallation, SteamGame

try:
    import vdf as _vdf
except ImportError:  # pragma: no cover
    _vdf = None


# Known non-game Steam tools / runtimes to exclude from the game picker
NON_GAME_APPIDS = {
    228980,   # Steamworks Common Redistributables
    1070560,  # Steam Linux Runtime 1.0 (scout)
    1391110,  # Steam Linux Runtime 2.0 (soldier)
    1628350,  # Steam Linux Runtime 3.0 (sniper)
    1493710,  # Proton Experimental
    2180100,  # Proton Hotfix
    1887720,  # Proton 7.0
    2348590,  # Proton 8.0
    2805730,  # Proton 9.0
    3658110,  # Proton 10.0
    1580130,  # Proton 6.3
    1420170,  # Proton 5.13
    1245040,  # Proton 5.0
    1113280,  # Proton 4.11
    1054830,  # Proton 4.2
    961940,   # Proton 3.16
    858280,   # Proton 3.7
    1826330,  # Proton EasyAntiCheat Runtime
    1161040,  # Proton BattlEye Runtime
    250820,   # SteamVR
    4183110,  # Steam Linux Runtime 4.0
}

NON_GAME_NAME_PREFIXES = (
    "proton ",
    "proton-",
    "steam linux runtime",
    "steamworks common redistributables",
    "steam controller configs",
)


def parse_text_vdf(text: str) -> dict[str, Any]:
    """Parse Valve KeyValue (text VDF / ACF) files, using `vdf` or pure-Python fallback."""
    if _vdf is not None:
        return _vdf.loads(text)

    # Pure-Python fallback tokenizer for standard text VDF
    token_re = re.compile(r'"((?:\\.|[^"\\])*)"|(\{)|(\})|([^\s{}"]+)')
    tokens: list[tuple[str, str]] = []
    for line in text.splitlines():
        # Strip // comments outside quotes
        in_quote = False
        cleaned_chars = []
        i = 0
        while i < len(line):
            ch = line[i]
            if ch == '"' and (i == 0 or line[i - 1] != "\\"):
                in_quote = not in_quote
            if not in_quote and ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
                break
            cleaned_chars.append(ch)
            i += 1
        cleaned = "".join(cleaned_chars)
        for m in token_re.finditer(cleaned):
            if m.group(1) is not None:
                val = m.group(1).replace(r"\\", "\\").replace(r'\"', '"')
                tokens.append(("STR", val))
            elif m.group(2):
                tokens.append(("LBRACE", "{"))
            elif m.group(3):
                tokens.append(("RBRACE", "}"))
            elif m.group(4):
                tokens.append(("STR", m.group(4)))

    pos = 0

    def parse_block() -> dict[str, Any]:
        nonlocal pos
        obj: dict[str, Any] = {}
        while pos < len(tokens):
            kind, val = tokens[pos]
            if kind == "RBRACE":
                pos += 1
                break
            if kind != "STR":
                pos += 1
                continue
            key = val
            pos += 1
            if pos >= len(tokens):
                break
            next_kind, next_val = tokens[pos]
            if next_kind == "LBRACE":
                pos += 1
                obj[key] = parse_block()
            elif next_kind == "STR":
                pos += 1
                obj[key] = next_val
        return obj

    return parse_block()


def load_vdf_file(path: Path) -> dict[str, Any]:
    try:
        return parse_text_vdf(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}


def _ci_get(mapping: dict[str, Any], key: str, default: Any = None) -> Any:
    if not isinstance(mapping, dict):
        return default
    if key in mapping:
        return mapping[key]
    low = key.lower()
    for k, v in mapping.items():
        if isinstance(k, str) and k.lower() == low:
            return v
    return default


def find_steam_roots(
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> list[Path]:
    """Return existing Steam installation root directories (native, XDG, Flatpak, Snap)."""
    env_map = os.environ if env is None else env
    home_dir = Path.home() if home is None else home

    candidates: list[Path] = []
    xdg_data = env_map.get("XDG_DATA_HOME", "").strip()
    if xdg_data and os.path.isabs(xdg_data):
        candidates.append(Path(xdg_data) / "Steam")

    candidates.extend(
        [
            home_dir / ".local/share/Steam",
            home_dir / ".steam/steam",
            home_dir / ".steam/root",
            home_dir / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
            home_dir / ".var/app/com.valvesoftware.Steam/data/Steam",
            home_dir / "snap/steam/common/.local/share/Steam",
        ]
    )

    seen: set[Path] = set()
    roots: list[Path] = []
    for path in candidates:
        try:
            if not (path.is_dir() and (path / "steamapps").is_dir()):
                continue
            resolved = path.resolve()
        except OSError:
            continue
        if resolved not in seen:
            seen.add(resolved)
            roots.append(resolved)
    return roots


def is_flatpak_steam_root(steam_root: Optional[Path]) -> bool:
    """Return True if `steam_root` belongs to a Flatpak Steam installation."""
    if steam_root is None:
        return False
    parts = steam_root.parts
    for idx in range(len(parts) - 2):
        if parts[idx] == ".var" and parts[idx + 1] == "app" and parts[idx + 2] == "com.valvesoftware.Steam":
            return True
    return False


def get_primary_steam_root(
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Optional[Path]:
    roots = find_steam_roots(env=env, home=home)
    return roots[0] if roots else None


def discover_library_folders(steam_root: Path) -> tuple[list[Path], list[Path]]:
    """Return (existing_libraries, missing_libraries) from libraryfolders.vdf."""
    existing: list[Path] = []
    missing: list[Path] = []
    seen: set[Path] = set()

    def add_lib(p: Path) -> None:
        try:
            key = p.resolve() if p.exists() else p
        except OSError:
            key = p
        if key in seen:
            return
        seen.add(key)
        if (p / "steamapps").is_dir():
            existing.append(p)
        else:
            missing.append(p)

    add_lib(steam_root)

    vdf_path = steam_root / "steamapps" / "libraryfolders.vdf"
    if vdf_path.is_file():
        data = load_vdf_file(vdf_path)
        folders = _ci_get(data, "libraryfolders", {})
        if isinstance(folders, dict):
            for entry in folders.values():
                if isinstance(entry, dict):
                    raw_path = _ci_get(entry, "path")
                    if raw_path:
                        add_lib(Path(str(raw_path)))
                elif isinstance(entry, str) and entry.startswith("/"):
                    add_lib(Path(entry))

    return existing, missing


def _map_valve_proton_tool_id(folder_name: str) -> str:
    """Convert Steam common Proton folder names into Steam's CompatToolMapping IDs."""
    low = folder_name.lower().strip()
    if "experimental" in low:
        return "proton_experimental"
    if "hotfix" in low:
        return "proton_hotfix"
    m = re.search(r"proton\s*[- ]?\s*(\d+(?:\.\d+)?)", low)
    if m:
        ver = m.group(1)
        if ver.endswith(".0"):
            ver = ver[:-2]
        return f"proton_{ver}"
    return folder_name


def discover_proton_installations(
    steam_root: Optional[Path] = None,
    libraries: Optional[list[Path]] = None,
    compat_dirs: Optional[Sequence[Path]] = None,
) -> list[ProtonInstallation]:
    """Find all installed Valve Proton and custom compatibility tools (e.g. GE-Proton)."""
    if steam_root is None:
        steam_root = get_primary_steam_root()
    if steam_root is None:
        return []
    if libraries is None:
        libraries, _ = discover_library_folders(steam_root)

    protons: list[ProtonInstallation] = []
    seen_paths: set[Path] = set()

    # 1. Custom compatibility tools (e.g. GE-Proton and other community Proton builds)
    search_compat_dirs: Sequence[Path] = (
        compat_dirs
        if compat_dirs is not None
        else [
            steam_root / "compatibilitytools.d",
            Path.home() / ".steam/root/compatibilitytools.d",
            Path("/usr/local/share/steam/compatibilitytools.d"),
            Path("/usr/share/steam/compatibilitytools.d"),
        ]
    )
    seen_compat_dirs: set[Path] = set()
    for compat_dir in search_compat_dirs:
        try:
            if not compat_dir.is_dir():
                continue
            resolved_dir = compat_dir.resolve()
        except OSError:
            continue
        if resolved_dir in seen_compat_dirs:
            continue
        seen_compat_dirs.add(resolved_dir)

        try:
            entries = sorted(compat_dir.iterdir(), reverse=True)
        except OSError:
            continue
        for entry in entries:
            try:
                if not entry.is_dir():
                    continue
                proton_script = entry / "proton"
                if not proton_script.is_file():
                    continue
                resolved = entry.resolve()
            except OSError:
                continue
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)

            tool_id = entry.name
            display_name = entry.name
            vdf_file = entry / "compatibilitytool.vdf"
            if vdf_file.is_file():
                vdata = load_vdf_file(vdf_file)
                tools = _ci_get(_ci_get(vdata, "compatibilitytools", {}), "compat_tools", {})
                if isinstance(tools, dict) and tools:
                    first_key = next(iter(tools))
                    tool_id = str(first_key)
                    tinfo = tools[first_key]
                    if isinstance(tinfo, dict):
                        display_name = str(_ci_get(tinfo, "display_name", tool_id))

            protons.append(
                ProtonInstallation(
                    name=display_name,
                    tool_id=tool_id,
                    path=resolved,
                    proton_script=resolved / "proton",
                    is_custom=True,
                )
            )

    # 2. Official Steam Proton installations in library steamapps/common
    for lib in libraries:
        common_dir = lib / "steamapps" / "common"
        try:
            if not common_dir.is_dir():
                continue
            common_entries = sorted(common_dir.iterdir(), reverse=True)
        except OSError:
            continue
        for entry in common_entries:
            try:
                if not entry.is_dir():
                    continue
                proton_script = entry / "proton"
                if not proton_script.is_file():
                    continue
                resolved = entry.resolve()
            except OSError:
                continue
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            protons.append(
                ProtonInstallation(
                    name=entry.name,
                    tool_id=_map_valve_proton_tool_id(entry.name),
                    path=resolved,
                    proton_script=resolved / "proton",
                    is_custom=False,
                )
            )

    return protons


def load_compat_tool_mapping(steam_root: Path) -> dict[str, str]:
    """Read per-appid (and default '0') CompatToolMapping from config/config.vdf."""
    config_vdf = steam_root / "config" / "config.vdf"
    if not config_vdf.is_file():
        return {}
    data = load_vdf_file(config_vdf)
    store = _ci_get(data, "InstallConfigStore", {})
    steam_node = _ci_get(
        _ci_get(_ci_get(store, "Software", {}), "Valve", {}), "Steam", {}
    )
    mapping_node = _ci_get(steam_node, "CompatToolMapping", {})
    result: dict[str, str] = {}
    if isinstance(mapping_node, dict):
        for appid_str, info in mapping_node.items():
            if isinstance(info, dict):
                name = _ci_get(info, "name")
                if name:
                    result[str(appid_str)] = str(name)
    return result


def detect_proton_from_config_info(compatdata_path: Path) -> Optional[Path]:
    """Inspect compatdata/<appid>/config_info to find the exact Proton dir that last ran this prefix."""
    config_info = compatdata_path / "config_info"
    if not config_info.is_file():
        return None
    try:
        lines = config_info.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None

    for line in lines:
        line = line.strip()
        if not line.startswith("/"):
            continue
        p = Path(line)
        # Walk up looking for a directory containing the `proton` executable script
        for ancestor in [p, *p.parents]:
            if (ancestor / "proton").is_file():
                return ancestor
    return None


def resolve_proton_for_game(
    game: SteamGame,
    protons: list[ProtonInstallation],
    compat_mapping: dict[str, str],
    override_name: str = "",
) -> Optional[ProtonInstallation]:
    """Determine the best ProtonInstallation for a Steam game."""
    if not protons:
        return None

    by_id = {p.tool_id.lower(): p for p in protons}
    by_name = {p.name.lower(): p for p in protons}
    by_path = {p.path.resolve(): p for p in protons}

    # 1. Explicit user override
    if override_name:
        key = override_name.lower()
        if key in by_id:
            return by_id[key]
        if key in by_name:
            return by_name[key]
        p = Path(override_name)
        if p.is_dir() and (p / "proton").is_file():
            return ProtonInstallation(
                name=p.name, tool_id=p.name, path=p, proton_script=p / "proton", is_custom=True
            )

    # 2. Per-game CompatToolMapping in Steam config.vdf
    mapped_tool = compat_mapping.get(str(game.appid))
    if mapped_tool:
        key = mapped_tool.lower()
        if key in by_id:
            return by_id[key]
        if key in by_name:
            return by_name[key]

    # 3. Exact Proton path recorded in compatdata/<appid>/config_info
    if game.compatdata_path:
        detected_path = detect_proton_from_config_info(game.compatdata_path)
        if detected_path:
            resolved = detected_path.resolve()
            if resolved in by_path:
                return by_path[resolved]
            if (resolved / "proton").is_file():
                return ProtonInstallation(
                    name=resolved.name,
                    tool_id=resolved.name,
                    path=resolved,
                    proton_script=resolved / "proton",
                    is_custom=True,
                )

    # 4. Global default in Steam config.vdf ("0")
    default_tool = compat_mapping.get("0")
    if default_tool:
        key = default_tool.lower()
        if key in by_id:
            return by_id[key]
        if key in by_name:
            return by_name[key]

    # 5. Fallback: Proton Experimental or first available Proton
    if "proton_experimental" in by_id:
        return by_id["proton_experimental"]
    return protons[0]


def _find_header_image(steam_root: Path, appid: int) -> Optional[Path]:
    cache = steam_root / "appcache" / "librarycache"
    if not cache.is_dir():
        return None
    candidates = [
        cache / f"{appid}_header.jpg",
        cache / str(appid) / "header.jpg",
        cache / f"{appid}_library_600x900.jpg",
        cache / str(appid) / "library_600x900.jpg",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def _is_non_game(appid: int, name: str) -> bool:
    if appid in NON_GAME_APPIDS:
        return True
    low = name.lower().strip()
    return any(low.startswith(prefix) for prefix in NON_GAME_NAME_PREFIXES)


def _compute_shortcut_appid(exe: str, appname: str) -> int:
    """Compute Steam's unsigned 32-bit shortcut AppID (matches compatdata folder name)."""
    crc = binascii.crc32((exe + appname).encode("utf-8")) & 0xFFFFFFFF
    return crc | 0x80000000


def _discover_non_steam_shortcuts(steam_root: Path) -> list[SteamGame]:
    if _vdf is None:
        return []
    userdata = steam_root / "userdata"
    if not userdata.is_dir():
        return []

    shortcuts: list[SteamGame] = []
    seen_ids: set[int] = set()

    for user_dir in userdata.iterdir():
        if not user_dir.is_dir() or not user_dir.name.isdigit():
            continue
        shortcuts_file = user_dir / "config" / "shortcuts.vdf"
        if not shortcuts_file.is_file():
            continue
        try:
            with shortcuts_file.open("rb") as f:
                data = _vdf.binary_load(f)
        except Exception:
            continue

        entries = _ci_get(data, "shortcuts", {})
        if not isinstance(entries, dict):
            continue
        for item in entries.values():
            if not isinstance(item, dict):
                continue
            name = str(_ci_get(item, "AppName", "")).strip()
            exe = str(_ci_get(item, "Exe", "")).strip()
            if not name:
                continue
            raw_appid = _ci_get(item, "appid")
            if isinstance(raw_appid, int):
                appid = raw_appid & 0xFFFFFFFF
            else:
                appid = _compute_shortcut_appid(exe, name)
            if appid in seen_ids:
                continue
            seen_ids.add(appid)

            compat = steam_root / "steamapps" / "compatdata" / str(appid)
            start_dir = str(_ci_get(item, "StartDir", "")).strip().strip('"')
            shortcuts.append(
                SteamGame(
                    appid=appid,
                    name=name,
                    library_path=steam_root,
                    install_dir=Path(start_dir) if start_dir else None,
                    compatdata_path=compat if compat.is_dir() else compat,
                    is_shortcut=True,
                    shortcut_exe=exe.strip('"'),
                )
            )
    return shortcuts


def discover_steam_games(
    steam_root: Optional[Path] = None,
) -> tuple[list[SteamGame], list[ProtonInstallation], list[Path]]:
    """Discover all installed Steam games, Non-Steam shortcuts, Proton tools, and unmounted libraries."""
    if steam_root is None:
        steam_root = get_primary_steam_root()
    if steam_root is None:
        return [], [], []

    libraries, missing_libraries = discover_library_folders(steam_root)
    protons = discover_proton_installations(steam_root, libraries)
    compat_mapping = load_compat_tool_mapping(steam_root)

    games: list[SteamGame] = []
    seen_appids: set[int] = set()

    for lib in libraries:
        steamapps = lib / "steamapps"
        for manifest in sorted(steamapps.glob("appmanifest_*.acf")):
            data = load_vdf_file(manifest)
            state = _ci_get(data, "AppState", {})
            if not isinstance(state, dict):
                continue
            raw_appid = _ci_get(state, "appid")
            name = str(_ci_get(state, "name", "")).strip()
            if not raw_appid or not name:
                continue
            try:
                appid = int(raw_appid)
            except ValueError:
                continue
            if appid in seen_appids or _is_non_game(appid, name):
                continue
            seen_appids.add(appid)

            installdir = str(_ci_get(state, "installdir", "")).strip()
            install_path = (steamapps / "common" / installdir) if installdir else None

            # Locate compatdata in this library first, else primary steam_root
            lib_compat = steamapps / "compatdata" / str(appid)
            root_compat = steam_root / "steamapps" / "compatdata" / str(appid)
            if (lib_compat / "pfx").is_dir():
                compat_path = lib_compat
            elif (root_compat / "pfx").is_dir():
                compat_path = root_compat
            elif lib_compat.is_dir():
                compat_path = lib_compat
            else:
                compat_path = lib_compat

            game = SteamGame(
                appid=appid,
                name=name,
                library_path=lib,
                install_dir=install_path,
                compatdata_path=compat_path,
                proton_tool_id=compat_mapping.get(str(appid)),
                header_image=_find_header_image(steam_root, appid),
            )
            resolved_proton = resolve_proton_for_game(game, protons, compat_mapping)
            if resolved_proton:
                game.proton_path = resolved_proton.path
                if not game.proton_tool_id:
                    game.proton_tool_id = resolved_proton.tool_id
            games.append(game)

    # Also include Non-Steam shortcuts configured in Steam
    for shortcut in _discover_non_steam_shortcuts(steam_root):
        if shortcut.appid not in seen_appids:
            seen_appids.add(shortcut.appid)
            resolved_proton = resolve_proton_for_game(shortcut, protons, compat_mapping)
            if resolved_proton:
                shortcut.proton_path = resolved_proton.path
                shortcut.proton_tool_id = resolved_proton.tool_id
            games.append(shortcut)

    games.sort(key=lambda g: (not g.has_prefix, g.name.lower()))
    return games, protons, missing_libraries
