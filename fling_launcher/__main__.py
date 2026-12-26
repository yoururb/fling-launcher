"""CLI & GUI entry point for FLiNG Launcher."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(
        prog="fling-launcher",
        description="Launch FLiNG trainers alongside Steam/Proton and Wine games on Linux.",
    )
    parser.add_argument(
        "--list-games",
        action="store_true",
        help="List detected Steam games and Proton installations and exit.",
    )
    parser.add_argument(
        "--trainer",
        type=Path,
        default=None,
        help="Optional trainer file (.exe/.zip/.rar/.7z) to inspect and print parsed metadata.",
    )
    parsed, remaining = parser.parse_known_args(args)

    if parsed.list_games:
        from .steam import discover_steam_games

        games, protons, missing = discover_steam_games()
        print(f"Detected Proton installations ({len(protons)}):")
        for p in protons:
            print(f"  - {p.name} [{p.tool_id}] -> {p.path}")
        print(f"\nDetected Steam games ({len(games)}):")
        for g in games:
            status = "prefix OK" if g.has_prefix else "no prefix"
            print(f"  - {g.name} (AppID {g.appid}, {status}, proton={g.proton_tool_id})")
        if missing:
            print("\nUnmounted / inaccessible Steam libraries:")
            for m in missing:
                print(f"  - {m}")
        return 0

    if parsed.trainer is not None:
        from .trainers import inspect_trainer_path

        meta = inspect_trainer_path(parsed.trainer)
        print(f"Source:        {meta.source_path}")
        print(f"Executable:    {meta.exe_path}")
        print(f"Detected Game: {meta.detected_game}")
        print(f"Version:       {meta.version or 'unknown'}")
        print(f"Cheats:        {f'Plus {meta.cheat_count}' if meta.cheat_count else 'unknown'}")
        return 0

    from .ui.app import run_gui

    return run_gui([sys.argv[0], *remaining])


if __name__ == "__main__":
    raise SystemExit(main())
