"""Optional Steam Launch Option wrapper: `fling-wrap %command%`.

When placed in a Steam game's Launch Options (`fling-wrap %command%`), this wrapper
looks up the saved FLiNG trainer profile for `$SteamAppId` and sets Proton's built-in
`PROTON_REMOTE_DEBUG_CMD` so Steam/Proton launches the trainer inside the exact same
Pressure Vessel container and wineserver as the game.
"""

from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

from .runner import find_running_trainer_pids
from .store import ProfileStore
from .trainers import stage_trainer_in_home


def prepare_wrapper_env(
    env: dict[str, str],
    store: ProfileStore | None = None,
) -> tuple[dict[str, str], str]:
    """Return (updated_env, status_message) for a Steam %command% invocation."""
    updated = dict(env)
    raw_appid = updated.get("SteamAppId") or updated.get("SteamGameId") or ""
    if not raw_appid.isdigit():
        return updated, "No SteamAppId in environment; launching game unmodified."

    appid = int(raw_appid)
    profile_store = store or ProfileStore()
    profile = profile_store.find_by_steam_appid(appid)
    if profile is None or not profile.trainer_exe_path:
        return updated, f"No FLiNG trainer paired with AppID {appid}; launching game normally."

    trainer_path = Path(profile.trainer_exe_path).expanduser()
    if not trainer_path.is_file():
        return updated, f"Paired trainer missing ({trainer_path}); launching game normally."

    if profile.stage_trainer_in_home:
        trainer_path = stage_trainer_in_home(trainer_path)

    existing = find_running_trainer_pids(trainer_path)
    if existing:
        return (
            updated,
            f"Trainer already running (PID {', '.join(map(str, existing))}); skipping duplicate injection.",
        )

    updated["PROTON_REMOTE_DEBUG_CMD"] = shlex.quote(str(trainer_path))
    rw_mounts = updated.get("PRESSURE_VESSEL_FILESYSTEMS_RW", "")
    trainer_dir = str(trainer_path.parent)
    if trainer_dir not in rw_mounts.split(":"):
        updated["PRESSURE_VESSEL_FILESYSTEMS_RW"] = (
            f"{rw_mounts}:{trainer_dir}" if rw_mounts else trainer_dir
        )
    updated.update(profile.extra_env)
    return updated, f"Injecting FLiNG trainer into Proton session: {trainer_path.name}"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print(
            "Usage (in Steam Game Properties -> Launch Options):\n"
            "  fling-wrap %command%\n",
            file=sys.stderr,
        )
        return 2

    updated_env, message = prepare_wrapper_env(dict(os.environ))
    print(f"[fling-wrap] {message}", file=sys.stderr, flush=True)
    os.execvpe(args[0], args, updated_env)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
