"""Core Linux launch engine: runs games alongside FLiNG trainers in the same Wine/Proton prefix."""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .models import LaunchProfile, ProtonInstallation, SteamGame
from .paths import (
    build_subprocess_env,
    get_last_launch_log,
    get_prefixes_dir,
    resolve_default_wine_prefix,
)
from .steam import (
    discover_steam_games,
    find_steam_roots,
    get_primary_steam_root,
    is_flatpak_steam_root,
    load_compat_tool_mapping,
    resolve_proton_for_game,
)
from .trainers import stage_trainer_in_home

LogCallback = Callable[[str], None]
StateCallback = Callable[[str, str], None]  # (state_code, human_message)

DEFAULT_PREFIXES_DIR = get_prefixes_dir()
LAST_LAUNCH_LOG = get_last_launch_log()
FLING_DOTNET_VERBS = ("dotnet48", "wininet", "vcrun2019")
FLATPAK_STEAM_APP_ID = "com.valvesoftware.Steam"


def is_flatpak_steam_installed(flatpak_bin: Optional[str] = None) -> bool:
    """Return True if Flatpak Steam (`com.valvesoftware.Steam`) is installed."""
    fp = flatpak_bin or shutil.which("flatpak")
    if not fp:
        return False
    try:
        res = subprocess.run(
            [fp, "info", FLATPAK_STEAM_APP_ID],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def build_steam_launch_command(
    appid: int,
    steam_root: Optional[Path] = None,
    *,
    which: Callable[[str], Optional[str]] = shutil.which,
    flatpak_steam_checker: Optional[Callable[[str], bool]] = None,
) -> tuple[list[str], str]:
    """Return `(command, method)` to launch a Steam game via native Steam, Flatpak Steam, or xdg-open."""
    uri = f"steam://rungameid/{appid}"
    check_flatpak = flatpak_steam_checker or is_flatpak_steam_installed

    flatpak_bin = which("flatpak")
    steam_bin = which("steam")
    xdg_open_bin = which("xdg-open")

    if is_flatpak_steam_root(steam_root):
        if flatpak_bin and check_flatpak(flatpak_bin):
            return [flatpak_bin, "run", FLATPAK_STEAM_APP_ID, uri], "flatpak"
        if xdg_open_bin:
            return [xdg_open_bin, uri], "xdg-open"
        raise RuntimeError(
            "Flatpak Steam library detected, but neither 'flatpak' (with com.valvesoftware.Steam) "
            "nor 'xdg-open' is available to launch the game."
        )

    if steam_bin:
        return [steam_bin, uri], "steam"
    if flatpak_bin and check_flatpak(flatpak_bin):
        return [flatpak_bin, "run", FLATPAK_STEAM_APP_ID, uri], "flatpak"
    if xdg_open_bin:
        return [xdg_open_bin, uri], "xdg-open"

    raise RuntimeError(
        "Could not launch Steam game: neither 'steam', Flatpak Steam, nor 'xdg-open' was found in PATH."
    )


def check_prefix_has_dotnet(prefix_path: Optional[Path]) -> bool:
    """Return True if Microsoft .NET Framework 4.x (required by modern FLiNG WPF trainers) is installed."""
    if prefix_path is None or not prefix_path.is_dir():
        return False
    # Check for native WPF/mscorlib files installed by dotnet40/dotnet48 (absent in Wine-Mono)
    wpf_candidates = (
        prefix_path / "drive_c/windows/Microsoft.NET/Framework64/v4.0.30319/WPF/PresentationFramework.dll",
        prefix_path / "drive_c/windows/Microsoft.NET/Framework/v4.0.30319/WPF/PresentationFramework.dll",
    )
    if any(p.is_file() for p in wpf_candidates):
        return True
    user_reg = prefix_path / "user.reg"
    if user_reg.is_file():
        try:
            text = user_reg.read_text(encoding="utf-8", errors="ignore")
            if '"mscoree"="native"' in text or '"mscoree"="native,builtin"' in text:
                return True
        except OSError:
            pass
    return False

# Env vars safe to mirror from a live wineserver so our trainer client matches the running session
SYNC_ENV_KEYS = (
    "WINEESYNC",
    "WINEFSYNC",
    "WINENTSYNC",
    "PROTON_NO_ESYNC",
    "PROTON_NO_FSYNC",
    "PROTON_NO_NTSYNC",
    "PROTON_USE_NTSYNC",
    "PROTON_ENABLE_WAYLAND",
    "WINE_LARGE_ADDRESS_AWARE",
)

DISPLAY_ENV_KEYS = (
    "DISPLAY",
    "XAUTHORITY",
    "WAYLAND_DISPLAY",
    "XDG_RUNTIME_DIR",
)


@dataclass
class LiveWineserver:
    """Information inspected from an active wineserver process in /proc."""

    pid: int
    wineprefix: str
    env: dict[str, str] = field(default_factory=dict)
    exe_path: Optional[Path] = None


# In-process registry of trainer paths currently in the middle of launching
_LAUNCHING_TRAINERS_LOCK = threading.Lock()
_LAUNCHING_TRAINERS: set[str] = set()


def _read_proc_cmdline(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return ""
    parts = [p.decode("utf-8", errors="replace") for p in raw.split(b"\x00") if p]
    return " ".join(parts)


def find_running_trainer_pids(trainer_exe: Path) -> list[int]:
    """Return PIDs of any currently running or launching instances of `trainer_exe`."""
    try:
        resolved = str(trainer_exe.expanduser().resolve())
    except OSError:
        resolved = str(trainer_exe)
    exe_name_lower = trainer_exe.name.lower()
    my_pid = os.getpid()
    pids: list[int] = []

    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return []

    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == my_pid:
            continue
        comm = _read_proc_comm(pid)
        if comm in ("steam", "steamwebhelper", "wineserver"):
            continue

        cmdline = _read_proc_cmdline(pid)
        cmdline_lower = cmdline.lower()
        if "fling_launcher" in cmdline_lower or "fling-launcher" in cmdline_lower:
            continue

        matched = False
        if exe_name_lower and exe_name_lower in cmdline_lower:
            matched = True
        else:
            env = _read_proc_environ(pid)
            if env.get("FLING_LAUNCHER_TRAINER") == "1":
                env_path = env.get("FLING_LAUNCHER_TRAINER_PATH", "")
                if env_path and (
                    env_path == resolved or Path(env_path).name.lower() == exe_name_lower
                ):
                    matched = True

        if matched:
            pids.append(pid)
    return pids


def is_trainer_already_active(trainer_exe: Path) -> tuple[bool, list[int]]:
    """Return (True, pids) if `trainer_exe` is already launching or running."""
    try:
        key = str(trainer_exe.expanduser().resolve())
    except OSError:
        key = str(trainer_exe)
    with _LAUNCHING_TRAINERS_LOCK:
        in_flight = key in _LAUNCHING_TRAINERS
    pids = find_running_trainer_pids(trainer_exe)
    return (in_flight or bool(pids)), pids


def _read_proc_environ(pid: int) -> dict[str, str]:
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes()
    except OSError:
        return {}
    env: dict[str, str] = {}
    for entry in raw.split(b"\x00"):
        if b"=" in entry:
            k, v = entry.split(b"=", 1)
            try:
                env[k.decode("utf-8", errors="replace")] = v.decode("utf-8", errors="replace")
            except Exception:
                continue
    return env


def _read_proc_comm(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/comm").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _read_proc_exe(pid: int) -> Optional[Path]:
    try:
        target = os.readlink(f"/proc/{pid}/exe")
        p = Path(target.replace(" (deleted)", ""))
        return p if p.exists() else None
    except OSError:
        return None


def _normalize_path_str(path_str: str) -> str:
    if not path_str:
        return ""
    try:
        return str(Path(path_str).expanduser().resolve())
    except OSError:
        return os.path.normpath(path_str)


def find_running_wineserver(
    prefix_path: Optional[Path] = None,
    appid: Optional[int] = None,
) -> Optional[LiveWineserver]:
    """Scan /proc for a live wineserver serving the target Wine/Proton prefix or Steam AppID."""
    target_prefix = _normalize_path_str(str(prefix_path)) if prefix_path else ""
    appid_str = str(appid) if appid is not None else ""

    proc_root = Path("/proc")
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return None

    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        comm = _read_proc_comm(pid)
        if comm != "wineserver":
            continue
        env = _read_proc_environ(pid)
        if not env:
            continue

        proc_prefix = _normalize_path_str(env.get("WINEPREFIX", ""))
        proc_compat = _normalize_path_str(env.get("STEAM_COMPAT_DATA_PATH", ""))
        proc_appid = env.get("SteamAppId") or env.get("SteamGameId") or ""

        matched = False
        if target_prefix and proc_prefix and proc_prefix == target_prefix:
            matched = True
        elif appid_str and proc_appid == appid_str:
            matched = True
        elif appid_str and proc_compat.endswith(f"/{appid_str}"):
            matched = True

        if matched:
            return LiveWineserver(
                pid=pid,
                wineprefix=proc_prefix or env.get("WINEPREFIX", ""),
                env=env,
                exe_path=_read_proc_exe(pid),
            )
    return None


def resolve_proton_from_live_wineserver(
    live_ws: Optional[LiveWineserver],
) -> Optional[ProtonInstallation]:
    """Derive the exact ProtonInstallation owning a running wineserver process."""
    if live_ws is None:
        return None

    candidates: list[Path] = []
    if live_ws.exe_path is not None:
        candidates.extend(live_ws.exe_path.parents)

    compat_tool_paths = live_ws.env.get("STEAM_COMPAT_TOOL_PATHS", "")
    for raw in compat_tool_paths.split(os.pathsep):
        raw = raw.strip()
        if raw:
            candidates.append(Path(raw))

    proton_path_env = live_ws.env.get("PROTON_PATH", "").strip()
    if proton_path_env:
        candidates.append(Path(proton_path_env))

    seen: set[Path] = set()
    for path in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        script = resolved / "proton"
        if script.is_file():
            return ProtonInstallation(
                name=resolved.name,
                tool_id=resolved.name,
                path=resolved,
                proton_script=script,
                is_custom="compatibilitytools.d" in str(resolved),
            )
    return None


def is_steam_game_active(
    appid: int,
    prefix_path: Optional[Path] = None,
    exclude_pids: Optional[set[int]] = None,
) -> bool:
    """Return True if Steam's game session / wineserver for `appid` is currently active."""
    exclude = exclude_pids or set()
    appid_str = str(appid)
    target_prefix = _normalize_path_str(str(prefix_path)) if prefix_path else ""
    compat_suffix = f"/compatdata/{appid_str}/pfx"

    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return True  # Err on the side of keeping the trainer alive if /proc read fails

    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid in exclude:
            continue
        comm = _read_proc_comm(pid)
        if comm in ("steam", "steamwebhelper", "steam-runtime-l"):
            continue
        env = _read_proc_environ(pid)
        if not env:
            continue
        # Ignore our own launched trainer processes (tagged with FLING_LAUNCHER_TRAINER=1)
        if env.get("FLING_LAUNCHER_TRAINER") == "1":
            continue
        if env.get("SteamAppId") == appid_str or env.get("SteamGameId") == appid_str:
            return True
        proc_prefix = _normalize_path_str(env.get("WINEPREFIX", ""))
        if proc_prefix:
            if target_prefix and proc_prefix == target_prefix:
                return True
            if proc_prefix.endswith(compat_suffix):
                return True
        proc_compat = _normalize_path_str(env.get("STEAM_COMPAT_DATA_PATH", ""))
        if proc_compat and proc_compat.endswith(f"/compatdata/{appid_str}"):
            return True
    return False


def build_trainer_command_for_steam(
    profile: LaunchProfile,
    trainer_exe: Path,
    compatdata_path: Path,
    steam_root: Path,
    proton: Optional[ProtonInstallation],
    live_ws: Optional[LiveWineserver] = None,
) -> tuple[list[str], dict[str, str]]:
    """Build the command and environment to launch a trainer inside a Steam game's Proton prefix."""
    env = build_subprocess_env()
    env["FLING_LAUNCHER_TRAINER"] = "1"
    env["FLING_LAUNCHER_TRAINER_PATH"] = str(trainer_exe.resolve())
    # Always capture real Wine errors instead of Proton's silent WINEDEBUG=-all
    env.setdefault("WINEDEBUG", "err+all,fixme-all")

    # Mirror sync & display env vars from the live wineserver so our client matches the game session
    if live_ws:
        for key in SYNC_ENV_KEYS:
            if key in live_ws.env:
                env[key] = live_ws.env[key]
        for key in DISPLAY_ENV_KEYS:
            if not env.get(key) and live_ws.env.get(key):
                env[key] = live_ws.env[key]

    if profile.runner == "protontricks":
        pt_launch = shutil.which("protontricks-launch")
        if not pt_launch:
            raise RuntimeError(
                "protontricks-launch was not found in PATH. Switch runner to 'Proton (Auto)' or install protontricks."
            )
        cmd = [pt_launch]
        if not profile.use_bwrap:
            cmd.append("--no-bwrap")
        cmd.extend(["--appid", str(profile.steam_appid), str(trainer_exe)])
        if profile.proton_override:
            env["PROTON_VERSION"] = profile.proton_override
        elif proton is not None:
            # Passing PROTON_VERSION avoids protontricks' appinfo.vdf lookup crash on newer Steam builds
            env["PROTON_VERSION"] = proton.name
        env.update(profile.extra_env)
        return cmd, env

    # Default: invoke Proton's wine binary directly so WINEDEBUG error output is visible
    # (calling `proton runinprefix` forces WINEDEBUG=-all and hides crashes/missing DLLs).
    if proton is not None and proton.wine_bin is not None and proton.dist_dir is not None:
        dist = proton.dist_dir
        prefix_path = compatdata_path / "pfx"
        env["WINEPREFIX"] = str(prefix_path)
        env["STEAM_COMPAT_DATA_PATH"] = str(compatdata_path)
        env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = str(steam_root)
        # Give the trainer its own WM_CLASS (`steam_app_fling_trainer`) so Linux docks show it
        # as a separate dock icon instead of grouping it into the game's `steam_app_<appid>` icon.
        env["SteamAppId"] = "fling_trainer"
        env["SteamGameId"] = "fling_trainer"
        env["WINEDLLPATH"] = os.pathsep.join(
            [str(dist / "lib64" / "wine"), str(dist / "lib" / "wine")]
        )
        lib_paths = [str(dist / "lib64"), str(dist / "lib")]
        if env.get("LD_LIBRARY_PATH"):
            lib_paths.append(env["LD_LIBRARY_PATH"])
        env["LD_LIBRARY_PATH"] = os.pathsep.join(lib_paths)
        env["PATH"] = os.pathsep.join([str(dist / "bin"), env.get("PATH", "")])
        env.update(profile.extra_env)
        cmd = [str(proton.wine_bin), str(trainer_exe)]
        return cmd, env

    if proton is None or not proton.proton_script.is_file():
        # Fall back to protontricks-launch if Proton could not be resolved
        pt_launch = shutil.which("protontricks-launch")
        if pt_launch:
            cmd = [pt_launch, "--no-bwrap", "--appid", str(profile.steam_appid), str(trainer_exe)]
            env.update(profile.extra_env)
            return cmd, env
        raise RuntimeError(
            "Could not locate a Proton installation for this Steam game. "
            "Select a Proton version in Launch Options or install GE-Proton / Proton."
        )

    env["STEAM_COMPAT_DATA_PATH"] = str(compatdata_path)
    env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = str(steam_root)
    env["SteamAppId"] = "fling_trainer"
    env["SteamGameId"] = "fling_trainer"
    env.update(profile.extra_env)

    cmd = [str(proton.proton_script), "runinprefix", str(trainer_exe)]
    return cmd, env


def build_custom_game_commands(
    profile: LaunchProfile,
    trainer_exe: Path,
    proton: Optional[ProtonInstallation],
    steam_root: Optional[Path],
    trainer_only: bool = False,
) -> tuple[Optional[list[str]], Optional[list[str]], dict[str, str], Path]:
    """Build (game_cmd, trainer_cmd, env, prefix_path) for a standalone/non-Steam Windows game."""
    game_exe = Path(profile.custom_game_exe).expanduser()
    game_args = shlex.split(profile.custom_game_args) if profile.custom_game_args.strip() else []

    if profile.custom_prefix_path.strip():
        base_prefix = Path(profile.custom_prefix_path).expanduser().resolve()
    elif profile.runner == "wine":
        base_prefix = resolve_default_wine_prefix()
    else:
        base_prefix = get_prefixes_dir() / f"custom-{profile.id}"

    base_prefix.mkdir(parents=True, exist_ok=True)
    env = build_subprocess_env()
    env.update(profile.extra_env)

    # System Wine mode
    if profile.runner == "wine":
        wine_bin = shutil.which("wine")
        if not wine_bin:
            raise RuntimeError("'wine' is not installed or not found in PATH.")
        env["WINEPREFIX"] = str(base_prefix)
        game_cmd = None if trainer_only else [wine_bin, str(game_exe), *game_args]
        trainer_cmd = [wine_bin, str(trainer_exe)]
        return game_cmd, trainer_cmd, env, base_prefix

    # UMU Launcher mode
    if profile.runner == "umu":
        umu_bin = shutil.which("umu-run")
        if not umu_bin:
            raise RuntimeError("'umu-run' is not installed or not found in PATH.")
        env["WINEPREFIX"] = str(base_prefix)
        env.setdefault("GAMEID", "0")
        if proton:
            env["PROTONPATH"] = str(proton.path)
        if not trainer_only and profile.launch_delay_seconds == 0:
            env["PROTON_REMOTE_DEBUG_CMD"] = shlex.quote(str(trainer_exe))
            return [umu_bin, str(game_exe), *game_args], None, env, base_prefix
        game_cmd = None if trainer_only else [umu_bin, str(game_exe), *game_args]
        trainer_cmd = [umu_bin, str(trainer_exe)]
        return game_cmd, trainer_cmd, env, base_prefix

    # Proton mode (proton_direct / proton_runinprefix fallback for custom games)
    if proton is None or not proton.proton_script.is_file():
        raise RuntimeError(
            "No Proton installation found. Install Proton/GE-Proton or switch runner to System Wine."
        )

    env["STEAM_COMPAT_DATA_PATH"] = str(base_prefix)
    env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = str(steam_root or (Path.home() / ".local/share/Steam"))
    env.setdefault("SteamAppId", "0")
    env.setdefault("SteamGameId", "0")

    actual_pfx = base_prefix / "pfx"
    if not trainer_only and profile.launch_delay_seconds == 0:
        # Proton natively launches PROTON_REMOTE_DEBUG_CMD inside the exact same session & wineserver
        env["PROTON_REMOTE_DEBUG_CMD"] = shlex.quote(str(trainer_exe))
        return [str(proton.proton_script), "run", str(game_exe), *game_args], None, env, actual_pfx

    game_cmd = None if trainer_only else [str(proton.proton_script), "run", str(game_exe), *game_args]
    trainer_cmd = [str(proton.proton_script), "runinprefix", str(trainer_exe)]
    return game_cmd, trainer_cmd, env, actual_pfx


class LaunchSession:
    """Manages an active game + FLiNG trainer launch lifecycle on background threads."""

    def __init__(
        self,
        profile: LaunchProfile,
        on_log: Optional[LogCallback] = None,
        on_state: Optional[StateCallback] = None,
    ) -> None:
        self.profile = profile
        self._on_log = on_log or (lambda msg: None)
        self._on_state = on_state or (lambda code, msg: None)
        self._cancel_event = threading.Event()
        self._lock = threading.Lock()
        self._game_proc: Optional[subprocess.Popen] = None
        self._trainer_proc: Optional[subprocess.Popen] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._saw_dotnet_error: bool = False

    def _log(self, message: str) -> None:
        timestamp = time.strftime("%H:%M:%S")
        line = f"[{timestamp}] {message}"
        try:
            log_path = get_last_launch_log()
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
        self._on_log(line)

    def _set_state(self, code: str, message: str) -> None:
        self._on_state(code, message)

    @property
    def is_active(self) -> bool:
        with self._lock:
            t_alive = self._trainer_proc is not None and self._trainer_proc.poll() is None
            g_alive = self._game_proc is not None and self._game_proc.poll() is None
        w_alive = self._worker_thread is not None and self._worker_thread.is_alive()
        return t_alive or g_alive or w_alive

    def start(self, trainer_only: bool = False) -> None:
        self._cancel_event.clear()
        try:
            log_path = get_last_launch_log()
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text("", encoding="utf-8")
        except OSError:
            pass
        self._worker_thread = threading.Thread(
            target=self._run,
            args=(trainer_only,),
            daemon=True,
            name=f"fling-launch-{self.profile.id}",
        )
        self._worker_thread.start()

    def stop(self) -> None:
        """Cancel any pending wait and terminate any launched trainer processes."""
        self._cancel_event.set()
        with self._lock:
            proc = self._trainer_proc
        if proc is not None and proc.poll() is None:
            self._log("Stopping FLiNG trainer process...")
            self._terminate_proc_group(proc)
        if self.profile.trainer_exe_path:
            leftover = find_running_trainer_pids(Path(self.profile.trainer_exe_path))
            for pid in leftover:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
        self._set_state("idle", "Stopped")

    def _terminate_proc_group(self, proc: subprocess.Popen) -> None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            try:
                proc.terminate()
            except OSError:
                pass
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except OSError:
                try:
                    proc.kill()
                except OSError:
                    pass

    def _stream_output(self, proc: subprocess.Popen, label: str) -> None:
        if proc.stdout is None:
            return
        try:
            for line in iter(proc.stdout.readline, ""):
                if not line:
                    break
                text = line.rstrip("\r\n")
                if text:
                    if "CoGetContextToken" in text or "e0434352" in text.lower():
                        self._saw_dotnet_error = True
                    self._log(f"[{label}] {text}")
        except Exception:
            pass

    def _spawn_logged(
        self,
        cmd: list[str],
        env: dict[str, str],
        cwd: Path,
        label: str,
    ) -> subprocess.Popen:
        self._log(f"Running ({label}): {shlex.join(cmd)}")
        proc = subprocess.Popen(
            cmd,
            env=env,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )
        t = threading.Thread(
            target=self._stream_output,
            args=(proc, label),
            daemon=True,
        )
        t.start()
        return proc

    def _sleep_cancellable(self, seconds: float) -> bool:
        """Sleep up to `seconds`. Returns False if cancelled."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self._cancel_event.is_set():
                return False
            time.sleep(min(0.25, max(0.0, end - time.monotonic())))
        return not self._cancel_event.is_set()

    def _run(self, trainer_only: bool) -> None:
        trainer_key: Optional[str] = None
        try:
            trainer_exe = Path(self.profile.trainer_exe_path).expanduser().resolve()
            if not trainer_exe.is_file():
                raise FileNotFoundError(f"Trainer executable not found: {trainer_exe}")

            if self.profile.stage_trainer_in_home:
                staged = stage_trainer_in_home(trainer_exe)
                if staged != trainer_exe:
                    self._log(f"Staged trainer inside $HOME for container access: {staged}")
                    trainer_exe = staged

            trainer_key = str(trainer_exe)
            # Atomic check-and-register so two clicks/sessions can never launch the same trainer twice
            with _LAUNCHING_TRAINERS_LOCK:
                already_launching = trainer_key in _LAUNCHING_TRAINERS
                running_pids = find_running_trainer_pids(trainer_exe)
                if already_launching or (trainer_only and running_pids):
                    pid_info = f" (PID {', '.join(map(str, running_pids))})" if running_pids else ""
                    self._log(
                        f"Trainer '{trainer_exe.name}' is already running/launching{pid_info} — blocked duplicate launch."
                    )
                    self._set_state("blocked", "Trainer already running — duplicate launch blocked")
                    trainer_key = None
                    return
                _LAUNCHING_TRAINERS.add(trainer_key)

            if self.profile.game_kind == "steam":
                self._run_steam(trainer_exe, trainer_only)
            else:
                self._run_custom(trainer_exe, trainer_only)

        except Exception as exc:
            self._log(f"ERROR: {exc}")
            self._set_state("error", str(exc))
        finally:
            if trainer_key is not None:
                with _LAUNCHING_TRAINERS_LOCK:
                    _LAUNCHING_TRAINERS.discard(trainer_key)

    def _resolve_target_steam_root(self) -> Optional[Path]:
        """Resolve the Steam root matching this profile (handling native + Flatpak installs)."""
        roots = find_steam_roots()
        hint_paths = [
            Path(p).expanduser()
            for p in (self.profile.steam_library_path, self.profile.steam_compatdata_path)
            if p
        ]
        for hint in hint_paths:
            if is_flatpak_steam_root(hint):
                for root in roots:
                    if is_flatpak_steam_root(root):
                        return root
            try:
                resolved_hint = hint.resolve()
            except OSError:
                resolved_hint = hint
            for root in roots:
                if resolved_hint == root or root in resolved_hint.parents:
                    return root
        return roots[0] if roots else None

    def _run_steam(self, trainer_exe: Path, trainer_only: bool) -> None:
        if not self.profile.steam_appid:
            raise ValueError("No Steam game selected.")

        appid = int(self.profile.steam_appid)
        steam_root = self._resolve_target_steam_root()
        if steam_root is None:
            raise RuntimeError("Steam installation directory not found.")

        games, protons, _ = discover_steam_games(steam_root)
        compat_mapping = load_compat_tool_mapping(steam_root)
        steam_game: Optional[SteamGame] = next((g for g in games if g.appid == appid), None)

        if self.profile.steam_compatdata_path:
            compatdata_path = Path(self.profile.steam_compatdata_path)
        elif steam_game and steam_game.compatdata_path:
            compatdata_path = steam_game.compatdata_path
        else:
            compatdata_path = steam_root / "steamapps" / "compatdata" / str(appid)

        prefix_path = compatdata_path / "pfx"
        proton = (
            resolve_proton_for_game(
                steam_game
                or SteamGame(
                    appid=appid,
                    name=self.profile.game_name or str(appid),
                    library_path=steam_root,
                    compatdata_path=compatdata_path,
                ),
                protons,
                compat_mapping,
                override_name=self.profile.proton_override,
            )
            if protons
            else None
        )

        self._log(f"Steam game: {self.profile.game_name} (AppID {appid})")
        self._log(f"Compatdata prefix: {compatdata_path}")
        if proton:
            self._log(f"Resolved Proton: {proton.name} ({proton.path})")

        live_ws = find_running_wineserver(prefix_path=prefix_path, appid=appid)

        if not trainer_only:
            if live_ws:
                self._log(
                    f"Game wineserver already running (PID {live_ws.pid}); skipping Steam launch."
                )
            else:
                if is_steam_game_active(appid=appid, prefix_path=prefix_path):
                    self._log(
                        f"Steam game session for AppID {appid} is already starting/running; skipping duplicate Steam launch."
                    )
                else:
                    self._set_state(
                        "launching_game", f"Launching {self.profile.game_name} via Steam…"
                    )
                    launch_cmd, method = build_steam_launch_command(
                        appid=appid, steam_root=steam_root
                    )
                    self._log(f"Launching Steam game ({method}): {shlex.join(launch_cmd)}")
                    subprocess.Popen(
                        launch_cmd,
                        env=build_subprocess_env(),
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )

                # Wait for game's Proton wineserver and prefix system32 to be ready
                self._set_state(
                    "waiting_prefix",
                    "Waiting for Steam/Proton to start the game prefix…",
                )
                deadline = time.monotonic() + 90.0
                while time.monotonic() < deadline:
                    if self._cancel_event.is_set():
                        self._log("Launch cancelled while waiting for game prefix.")
                        self._set_state("idle", "Cancelled")
                        return
                    live_ws = find_running_wineserver(prefix_path=prefix_path, appid=appid)
                    if live_ws:
                        if live_ws.wineprefix:
                            ws_pfx = Path(live_ws.wineprefix)
                            if ws_pfx.is_dir():
                                prefix_path = ws_pfx
                                if ws_pfx.name == "pfx":
                                    compatdata_path = ws_pfx.parent
                        if (prefix_path / "drive_c" / "windows" / "system32").is_dir():
                            self._log(
                                f"Detected live Proton wineserver (PID {live_ws.pid}) for prefix {prefix_path}"
                            )
                            break
                    time.sleep(0.75)

                if live_ws is None:
                    if not prefix_path.is_dir():
                        raise RuntimeError(
                            f"Timed out waiting for Steam to initialize Proton prefix at {prefix_path}. "
                            "Make sure the game uses Proton (Compatibility tab in Steam) and is not a native Linux binary."
                        )
                    self._log(
                        "Warning: Could not detect live wineserver PID; attempting to launch trainer into prefix anyway."
                    )

                delay = max(0, int(self.profile.launch_delay_seconds))
                if delay > 0:
                    self._set_state(
                        "waiting_delay",
                        f"Game started — launching FLiNG trainer in {delay}s…",
                    )
                    self._log(f"Waiting {delay}s before starting trainer…")
                    if not self._sleep_cancellable(delay):
                        self._log("Launch cancelled during delay.")
                        self._set_state("idle", "Cancelled")
                        return

                # Re-probe live wineserver after the delay in case a game launcher restarted wineserver
                refreshed_ws = find_running_wineserver(prefix_path=prefix_path, appid=appid)
                if refreshed_ws is not None:
                    live_ws = refreshed_ws
        else:
            if not prefix_path.is_dir():
                raise RuntimeError(
                    f"Proton prefix does not exist yet at {prefix_path}. Launch the game once first."
                )
            if live_ws:
                self._log(f"Attaching to running wineserver PID {live_ws.pid}.")
            else:
                self._log(
                    "Note: Game wineserver does not appear to be running yet; launching trainer in prefix anyway."
                )

        # Match the EXACT Proton version & compatdata path from the live wineserver if available
        if live_ws is not None:
            if live_ws.wineprefix:
                ws_pfx = Path(live_ws.wineprefix)
                if ws_pfx.is_dir():
                    prefix_path = ws_pfx
                    if ws_pfx.name == "pfx":
                        compatdata_path = ws_pfx.parent
            if not self.profile.proton_override:
                ws_proton = resolve_proton_from_live_wineserver(live_ws)
                if ws_proton is not None:
                    if proton is None or ws_proton.path != proton.path:
                        self._log(
                            f"Matched live wineserver Proton: {ws_proton.name} ({ws_proton.path})"
                        )
                    proton = ws_proton

        # Re-check right before spawning in case another instance (e.g. fling-wrap or previous launch) is already active
        existing_pids = find_running_trainer_pids(trainer_exe)
        if existing_pids:
            self._log(
                f"Trainer '{trainer_exe.name}' is already running (PID {', '.join(map(str, existing_pids))}) — "
                "blocked duplicate launch."
            )
            self._set_state("blocked", "Trainer already running — duplicate launch blocked")
            return

        # Launch the FLiNG trainer inside the game's Proton prefix
        self._set_state("running", f"Running trainer: {trainer_exe.name}")
        cmd, env = build_trainer_command_for_steam(
            profile=self.profile,
            trainer_exe=trainer_exe,
            compatdata_path=compatdata_path,
            steam_root=steam_root,
            proton=proton,
            live_ws=live_ws,
        )
        self._log(
            f"Env: WINEPREFIX={env.get('WINEPREFIX', '')} "
            f"DISPLAY={env.get('DISPLAY', '')} WAYLAND_DISPLAY={env.get('WAYLAND_DISPLAY', '')} "
            f"WINEFSYNC={env.get('WINEFSYNC', '')} PROTON_ENABLE_WAYLAND={env.get('PROTON_ENABLE_WAYLAND', '')}"
        )
        trainer_proc = self._spawn_logged(cmd, env, cwd=trainer_exe.parent, label="trainer")
        with self._lock:
            self._trainer_proc = trainer_proc

        # Monitor lifecycle (debounced auto-close so launcher handoffs never kill the trainer early)
        game_was_seen = False
        missed_polls = 0
        started_at = time.monotonic()
        while trainer_proc.poll() is None and not self._cancel_event.is_set():
            if self.profile.auto_close_trainer and not trainer_only:
                # Allow 15s grace period after launching trainer for game/launcher transitions
                if time.monotonic() - started_at >= 15.0:
                    active = is_steam_game_active(
                        appid=appid,
                        prefix_path=prefix_path,
                        exclude_pids={trainer_proc.pid},
                    )
                    if active:
                        game_was_seen = True
                        missed_polls = 0
                    elif game_was_seen:
                        missed_polls += 1
                        if missed_polls >= 6:
                            self._log("Steam game exited — closing FLiNG trainer automatically.")
                            self._terminate_proc_group(trainer_proc)
                            break
            time.sleep(2.0)

        rc = trainer_proc.poll()
        elapsed = time.monotonic() - started_at
        self._log(f"Trainer process exited (code {rc}, ran {elapsed:.1f}s).")
        if elapsed < 5.0 and not self._cancel_event.is_set():
            if self._saw_dotnet_error or not check_prefix_has_dotnet(prefix_path):
                self._log(
                    "CAUSE DETECTED: Modern FLiNG trainers use .NET Framework / WPF and crash under Wine-Mono "
                    "('CoGetContextToken apartment not initialised'). Close the game, click 'Install .NET Runtime' "
                    "in FLiNG Launcher to install dotnet48 + wininet + vcrun2019 into this game's prefix, then re-launch!"
                )
            else:
                self._log(
                    "Tip: Trainer exited very quickly. Try switching Proton version (e.g. GE-Proton) "
                    "or using Steam Launch Option `fling-wrap %command%`."
                )
        self._set_state("idle", "Ready")

    def _run_custom(self, trainer_exe: Path, trainer_only: bool) -> None:
        game_exe = Path(self.profile.custom_game_exe).expanduser()
        if not trainer_only and not game_exe.is_file():
            raise FileNotFoundError(f"Game executable not found: {game_exe}")

        steam_root = get_primary_steam_root()
        _, protons, _ = discover_steam_games(steam_root)
        proton: Optional[ProtonInstallation] = None
        if protons:
            if self.profile.proton_override:
                key = self.profile.proton_override.lower()
                proton = next(
                    (p for p in protons if p.tool_id.lower() == key or p.name.lower() == key),
                    protons[0],
                )
            else:
                proton = protons[0]

        game_cmd, trainer_cmd, env, prefix_path = build_custom_game_commands(
            profile=self.profile,
            trainer_exe=trainer_exe,
            proton=proton,
            steam_root=steam_root,
            trainer_only=trainer_only,
        )

        game_cwd = (
            Path(self.profile.custom_working_dir).expanduser()
            if self.profile.custom_working_dir.strip()
            else game_exe.parent
        )
        if not game_cwd.is_dir():
            game_cwd = trainer_exe.parent

        self._log(f"Custom game: {self.profile.game_name or game_exe.name}")
        self._log(f"Runner: {self.profile.runner} | Prefix: {prefix_path}")

        game_proc: Optional[subprocess.Popen] = None
        if game_cmd is not None:
            self._set_state("launching_game", f"Launching {self.profile.game_name or game_exe.name}…")
            game_proc = self._spawn_logged(game_cmd, env, cwd=game_cwd, label="game")
            with self._lock:
                self._game_proc = game_proc

            if trainer_cmd is None:
                # Trainer was launched simultaneously via PROTON_REMOTE_DEBUG_CMD
                self._log(
                    "Trainer launched simultaneously inside Proton via PROTON_REMOTE_DEBUG_CMD."
                )
                self._set_state("running", "Game + Trainer running")
                while game_proc.poll() is None and not self._cancel_event.is_set():
                    time.sleep(1.0)
                self._log(f"Game session exited (code {game_proc.poll()}).")
                self._set_state("idle", "Ready")
                return

            # Wait for prefix to initialize if newly created
            if self.profile.runner != "wine":
                pfx_deadline = time.monotonic() + 45.0
                while time.monotonic() < pfx_deadline and not self._cancel_event.is_set():
                    if (prefix_path / "drive_c" / "windows" / "system32").is_dir():
                        break
                    if game_proc.poll() is not None:
                        break
                    time.sleep(0.5)

            delay = max(1, int(self.profile.launch_delay_seconds))
            self._set_state("waiting_delay", f"Launching FLiNG trainer in {delay}s…")
            if not self._sleep_cancellable(delay):
                self._set_state("idle", "Cancelled")
                return

        if trainer_cmd is not None:
            existing_pids = find_running_trainer_pids(trainer_exe)
            if existing_pids:
                self._log(
                    f"Trainer '{trainer_exe.name}' is already running (PID {', '.join(map(str, existing_pids))}) — "
                    "blocked duplicate launch."
                )
                self._set_state("blocked", "Trainer already running — duplicate launch blocked")
                return
            trainer_env = dict(env)
            trainer_env["FLING_LAUNCHER_TRAINER"] = "1"
            trainer_env["FLING_LAUNCHER_TRAINER_PATH"] = str(trainer_exe.resolve())
            trainer_env["SteamAppId"] = "fling_trainer"
            trainer_env["SteamGameId"] = "fling_trainer"
            self._set_state("running", f"Running trainer: {trainer_exe.name}")
            trainer_proc = self._spawn_logged(
                trainer_cmd, trainer_env, cwd=trainer_exe.parent, label="trainer"
            )
            with self._lock:
                self._trainer_proc = trainer_proc

            started_at = time.monotonic()
            missed_polls = 0
            while trainer_proc.poll() is None and not self._cancel_event.is_set():
                if (
                    self.profile.auto_close_trainer
                    and game_proc is not None
                    and time.monotonic() - started_at >= 15.0
                ):
                    if game_proc.poll() is not None:
                        missed_polls += 1
                        if missed_polls >= 5:
                            self._log("Game exited — closing FLiNG trainer automatically.")
                            self._terminate_proc_group(trainer_proc)
                            break
                    else:
                        missed_polls = 0
                time.sleep(2.0)

            self._log(f"Trainer process exited (code {trainer_proc.poll()}).")

        self._set_state("idle", "Ready")


class DependencyInstallSession:
    """Installs FLiNG trainer .NET/runtime dependencies (dotnet48, wininet, vcrun2019) into a game's prefix."""

    def __init__(
        self,
        profile: LaunchProfile,
        verbs: tuple[str, ...] = FLING_DOTNET_VERBS,
        on_log: Optional[LogCallback] = None,
        on_state: Optional[StateCallback] = None,
        on_finished: Optional[Callable[[bool], None]] = None,
    ) -> None:
        self.profile = profile
        self.verbs = verbs
        self._on_log = on_log or (lambda msg: None)
        self._on_state = on_state or (lambda code, msg: None)
        self._on_finished = on_finished or (lambda ok: None)
        self._proc: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self._cancelled = False

    def _log(self, message: str) -> None:
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {message}"
        try:
            log_path = get_last_launch_log()
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
        self._on_log(line)

    @property
    def is_active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        self._cancelled = False
        try:
            log_path = get_last_launch_log()
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text("", encoding="utf-8")
        except OSError:
            pass
        self._thread = threading.Thread(
            target=self._run, daemon=True, name=f"fling-deps-{self.profile.id}"
        )
        self._thread.start()

    def stop(self) -> None:
        self._cancelled = True
        if self._proc is not None and self._proc.poll() is None:
            try:
                os.killpg(os.getpgid(self._proc.pid), signal.SIGTERM)
            except OSError:
                try:
                    self._proc.terminate()
                except OSError:
                    pass
        self._on_state("idle", "Dependency install cancelled")

    def _run(self) -> None:
        ok = False
        try:
            wt = shutil.which("winetricks")
            if not wt:
                raise RuntimeError(
                    "'winetricks' is not installed or not found in PATH. Install winetricks from your distro packages."
                )

            env = build_subprocess_env()
            env.pop("WINEARCH", None)
            env["WINETRICKS_LATEST_VERSION_CHECK"] = "disabled"

            steam_root = get_primary_steam_root()
            games, protons, _ = discover_steam_games(steam_root) if steam_root else ([], [], [])
            compat_mapping = load_compat_tool_mapping(steam_root) if steam_root else {}

            if self.profile.game_kind == "steam":
                if not self.profile.steam_appid:
                    raise ValueError("Select a Steam game first.")
                appid = int(self.profile.steam_appid)
                steam_game = next((g for g in games if g.appid == appid), None)
                if self.profile.steam_compatdata_path:
                    compat = Path(self.profile.steam_compatdata_path)
                elif steam_game and steam_game.compatdata_path:
                    compat = steam_game.compatdata_path
                elif steam_root:
                    compat = steam_root / "steamapps" / "compatdata" / str(appid)
                else:
                    raise RuntimeError("Could not locate Steam compatdata prefix for this game.")

                pfx = compat / "pfx"
                if not pfx.is_dir():
                    raise RuntimeError(
                        f"Proton prefix does not exist yet at {pfx}. Launch the game once in Steam first."
                    )
                if find_running_wineserver(prefix_path=pfx, appid=appid) is not None:
                    raise RuntimeError(
                        "Close the running game first before installing .NET Framework into its Proton prefix."
                    )

                proton = resolve_proton_for_game(
                    steam_game
                    or SteamGame(
                        appid=appid,
                        name=self.profile.game_name or str(appid),
                        library_path=steam_root or compat.parent.parent,
                        compatdata_path=compat,
                    ),
                    protons,
                    compat_mapping,
                    override_name=self.profile.proton_override,
                )
                if proton is None or proton.wine_bin is None or proton.dist_dir is None:
                    raise RuntimeError("Could not resolve a Proton installation for this Steam game.")

                dist = proton.dist_dir
                wineserver_bin = dist / "bin" / "wineserver"
                env["WINEPREFIX"] = str(pfx)
                env["WINE"] = str(proton.wine_bin)
                if wineserver_bin.is_file():
                    env["WINESERVER"] = str(wineserver_bin)
                env["WINEDLLPATH"] = os.pathsep.join(
                    [str(dist / "lib64" / "wine"), str(dist / "lib" / "wine")]
                )
                lib_paths = [str(dist / "lib64"), str(dist / "lib")]
                if env.get("LD_LIBRARY_PATH"):
                    lib_paths.append(env["LD_LIBRARY_PATH"])
                env["LD_LIBRARY_PATH"] = os.pathsep.join(lib_paths)
                env["PATH"] = os.pathsep.join([str(dist / "bin"), env.get("PATH", "")])
                if env.get("PROTON_NO_FSYNC") != "1" and "WINENTSYNC" not in env:
                    env.setdefault("WINEFSYNC", "1")
                self._log(f"Target Steam prefix: {pfx}")
                self._log(f"Using Proton wine: {proton.name} ({proton.wine_bin})")
            else:
                if self.profile.custom_prefix_path.strip():
                    base = Path(self.profile.custom_prefix_path).expanduser().resolve()
                elif self.profile.runner == "wine":
                    base = resolve_default_wine_prefix(env=env)
                else:
                    base = get_prefixes_dir() / f"custom-{self.profile.id}"
                pfx = base if self.profile.runner == "wine" else (base / "pfx")
                pfx.mkdir(parents=True, exist_ok=True)
                env["WINEPREFIX"] = str(pfx)
                if self.profile.runner != "wine" and protons:
                    proton = protons[0]
                    if self.profile.proton_override:
                        key = self.profile.proton_override.lower()
                        proton = next(
                            (p for p in protons if p.tool_id.lower() == key or p.name.lower() == key),
                            proton,
                        )
                    if proton.wine_bin and proton.dist_dir:
                        dist = proton.dist_dir
                        env["WINE"] = str(proton.wine_bin)
                        ws = dist / "bin" / "wineserver"
                        if ws.is_file():
                            env["WINESERVER"] = str(ws)
                        env["WINEDLLPATH"] = os.pathsep.join(
                            [str(dist / "lib64" / "wine"), str(dist / "lib" / "wine")]
                        )
                        env["PATH"] = os.pathsep.join([str(dist / "bin"), env.get("PATH", "")])

            cmd = [wt, "-q", *self.verbs]

            self._on_state("running", f"Installing {', '.join(self.verbs)} (this may take 2–5 min)…")
            self._log(f"Installing FLiNG trainer dependencies: {shlex.join(cmd)}")
            self._log("This downloads & installs Microsoft .NET Framework 4.8 — please wait until finished.")

            proc = subprocess.Popen(
                cmd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                start_new_session=True,
            )
            self._proc = proc
            if proc.stdout is not None:
                for line in iter(proc.stdout.readline, ""):
                    if not line:
                        break
                    text = line.rstrip("\r\n")
                    if text:
                        self._log(f"[deps] {text}")
            rc = proc.wait()
            if self._cancelled:
                self._log("Dependency installation cancelled.")
                self._on_state("idle", "Cancelled")
            elif rc == 0:
                ok = True
                self._log("Successfully installed FLiNG trainer dependencies (.NET 4.8 + wininet + vcrun2019)!")
                self._on_state("idle", ".NET runtime installed — ready to launch!")
            else:
                self._log(f"Dependency installer finished with exit code {rc}.")
                self._on_state("error", f"Dependency install failed (exit code {rc})")
        except Exception as exc:
            self._log(f"ERROR: {exc}")
            self._on_state("error", str(exc))
        finally:
            self._on_finished(ok)
