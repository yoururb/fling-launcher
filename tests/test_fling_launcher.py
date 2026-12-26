"""Automated tests for FLiNG Launcher."""

from __future__ import annotations

import os
import zipfile
from pathlib import Path
from unittest import mock
import unittest
import tempfile

from fling_launcher.models import AppSettings, LaunchProfile, ProtonInstallation, SteamGame
from fling_launcher.paths import (
    build_subprocess_env,
    get_config_dir,
    get_data_dir,
    get_default_bin_dir,
    get_original_gtk_theme,
    register_original_gtk_theme,
    resolve_default_wine_prefix,
    resolve_downloads_dir,
)
from fling_launcher.runner import (
    LiveWineserver,
    _LAUNCHING_TRAINERS,
    _LAUNCHING_TRAINERS_LOCK,
    build_custom_game_commands,
    build_steam_launch_command,
    build_trainer_command_for_steam,
    check_prefix_has_dotnet,
    find_running_trainer_pids,
    is_trainer_already_active,
    resolve_proton_from_live_wineserver,
)
from fling_launcher.steam import (
    detect_proton_from_config_info,
    discover_library_folders,
    discover_proton_installations,
    discover_steam_games,
    find_steam_roots,
    is_flatpak_steam_root,
    parse_text_vdf,
    resolve_proton_for_game,
)
from fling_launcher.store import ProfileStore, SettingsStore
from fling_launcher.trainers import (
    find_best_matching_games,
    inspect_trainer_path,
    parse_fling_filename,
    score_game_match,
)
from fling_launcher.wrapper import prepare_wrapper_env


class TestTrainerParsingAndExtraction(unittest.TestCase):
    def test_parse_standard_fling_filenames(self) -> None:
        game, ver, cheats = parse_fling_filename(
            "Cyberpunk 2077 v2.0-v2.2 Plus 45 Trainer.exe"
        )
        self.assertEqual(game, "Cyberpunk 2077")
        self.assertEqual(ver, "v2.0-v2.2")
        self.assertEqual(cheats, 45)

        game2, ver2, cheats2 = parse_fling_filename(
            "ELDEN.RING.v1.02-v1.16.Plus.40.Trainer-FLiNG.zip"
        )
        self.assertEqual(game2, "ELDEN RING")
        self.assertEqual(ver2, "v1.02-v1.16")
        self.assertEqual(cheats2, 40)

        game3, ver3, cheats3 = parse_fling_filename(
            "Hogwarts Legacy Early Access Plus 44 Trainer (Updated 2024.06.06).exe"
        )
        self.assertEqual(game3, "Hogwarts Legacy")
        self.assertEqual(ver3, "Early Access")
        self.assertEqual(cheats3, 44)

    def test_zip_extraction_and_multi_exe_ranking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zip_path = tmp_path / "Elden Ring v1.12 Plus 40 Trainer.zip"
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("readme.txt", "FLiNG trainer")
                zf.writestr("helper.exe", b"MZhelper")
                zf.writestr("Elden Ring v1.12 Plus 40 Trainer.exe", b"MZtrainer")

            cache_dir = tmp_path / "cache"
            meta = inspect_trainer_path(zip_path, cache_root=cache_dir)
            self.assertEqual(meta.exe_path.name, "Elden Ring v1.12 Plus 40 Trainer.exe")
            self.assertEqual(meta.detected_game, "Elden Ring")
            self.assertEqual(meta.cheat_count, 40)
            self.assertEqual(len(meta.available_exes), 2)

    def test_fuzzy_game_matching(self) -> None:
        games = [
            SteamGame(appid=1091500, name="Cyberpunk 2077", library_path=Path("/steam")),
            SteamGame(appid=1245620, name="ELDEN RING", library_path=Path("/steam")),
            SteamGame(appid=4001890, name="How to Fish", library_path=Path("/steam")),
        ]
        matches = find_best_matching_games("Elden Ring", games)
        self.assertTrue(matches)
        self.assertEqual(matches[0][0].appid, 1245620)
        self.assertGreaterEqual(matches[0][1], 0.95)
        self.assertGreater(score_game_match("Cyberpunk 2077", "Cyberpunk 2077"), 0.99)


class TestSteamDiscovery(unittest.TestCase):
    def test_vdf_parsing_and_steam_discovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Steam"
            steamapps = root / "steamapps"
            (steamapps / "common" / "Proton - Experimental").mkdir(parents=True)
            (steamapps / "common" / "Proton - Experimental" / "proton").write_text("#!/bin/sh\n")
            (steamapps / "compatdata" / "1091500" / "pfx").mkdir(parents=True)
            (steamapps / "compatdata" / "1091500" / "config_info").write_text(
                f"9.0\n{steamapps / 'common' / 'Proton - Experimental' / 'files' / 'lib'}\n"
            )
            (steamapps / "libraryfolders.vdf").write_text(
                f'"libraryfolders"\n{{\n\t"0"\n\t{{\n\t\t"path"\t\t"{root}"\n\t}}\n}}\n'
            )
            (steamapps / "appmanifest_1091500.acf").write_text(
                '"AppState"\n{\n\t"appid"\t\t"1091500"\n\t"name"\t\t"Cyberpunk 2077"\n\t"installdir"\t"Cyberpunk 2077"\n}\n'
            )
            # Non-game runtime should be excluded
            (steamapps / "appmanifest_228980.acf").write_text(
                '"AppState"\n{\n\t"appid"\t\t"228980"\n\t"name"\t\t"Steamworks Common Redistributables"\n}\n'
            )

            existing, missing = discover_library_folders(root)
            self.assertEqual(existing, [root])
            self.assertEqual(missing, [])

            games, protons, _ = discover_steam_games(root)
            self.assertEqual(len(games), 1)
            self.assertEqual(games[0].name, "Cyberpunk 2077")
            self.assertTrue(games[0].has_prefix)
            tool_ids = {p.tool_id for p in protons}
            self.assertIn("proton_experimental", tool_ids)

            detected_dir = detect_proton_from_config_info(steamapps / "compatdata" / "1091500")
            self.assertEqual(
                detected_dir, steamapps / "common" / "Proton - Experimental"
            )

            resolved = resolve_proton_for_game(games[0], protons, {})
            self.assertIsNotNone(resolved)
            assert resolved is not None
            self.assertEqual(resolved.tool_id, "proton_experimental")

    def test_text_vdf_parser(self) -> None:
        parsed = parse_text_vdf('"Root"\n{\n\t"Key"\t\t"Value"\n}\n')
        self.assertEqual(parsed["Root"]["Key"], "Value")

    def test_find_steam_roots_xdg_flatpak_snap_and_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            native = home / ".local/share/Steam"
            (native / "steamapps").mkdir(parents=True)
            # Symlink ~/.steam/steam -> ~/.local/share/Steam should deduplicate
            (home / ".steam").mkdir(parents=True)
            (home / ".steam/steam").symlink_to(native)

            xdg_root = home / "custom_xdg/Steam"
            (xdg_root / "steamapps").mkdir(parents=True)

            flatpak_root = home / ".var/app/com.valvesoftware.Steam/.local/share/Steam"
            (flatpak_root / "steamapps").mkdir(parents=True)
            # Symlink Flatpak data/Steam -> .local/share/Steam should deduplicate
            (home / ".var/app/com.valvesoftware.Steam/data").mkdir(parents=True)
            (home / ".var/app/com.valvesoftware.Steam/data/Steam").symlink_to(flatpak_root)

            snap_root = home / "snap/steam/common/.local/share/Steam"
            (snap_root / "steamapps").mkdir(parents=True)

            roots = find_steam_roots(
                env={"XDG_DATA_HOME": str(home / "custom_xdg")},
                home=home,
            )
            self.assertEqual(
                roots,
                [
                    xdg_root.resolve(),
                    native.resolve(),
                    flatpak_root.resolve(),
                    snap_root.resolve(),
                ],
            )
            self.assertTrue(is_flatpak_steam_root(flatpak_root))
            self.assertFalse(is_flatpak_steam_root(native))
            self.assertFalse(is_flatpak_steam_root(snap_root))

    def test_discover_proton_local_share_and_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            steam_root = t / "Steam"
            (steam_root / "steamapps").mkdir(parents=True)
            compat_a = t / "compat_a"
            compat_b = t / "compat_b"
            tool_a = compat_a / "GE-Proton-Test"
            tool_a.mkdir(parents=True)
            (tool_a / "proton").write_text("#!/bin/sh\n")

            tool_b = compat_b / "Custom-Proton-Local"
            tool_b.mkdir(parents=True)
            (tool_b / "proton").write_text("#!/bin/sh\n")
            # Symlink duplicate of tool_a in compat_b
            (compat_b / "GE-Proton-Symlink").symlink_to(tool_a)

            protons = discover_proton_installations(
                steam_root=steam_root,
                libraries=[steam_root],
                compat_dirs=[compat_a, compat_b, t / "does-not-exist", compat_a],
            )
            names = [p.name for p in protons]
            self.assertEqual(len(protons), 2)
            self.assertIn("GE-Proton-Test", names)
            self.assertIn("Custom-Proton-Local", names)


class TestRunnerAndWrapper(unittest.TestCase):
    def test_steam_trainer_command_inherits_live_sync_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            proton_dir = t / "GE-Proton"
            proton_dir.mkdir()
            proton_script = proton_dir / "proton"
            proton_script.write_text("#!/bin/sh\n")
            trainer = t / "Game Plus 10 Trainer.exe"
            trainer.write_bytes(b"MZ")
            compat = t / "compatdata" / "1091500"
            compat.mkdir(parents=True)

            proton = ProtonInstallation(
                name="GE-Proton",
                tool_id="GE-Proton",
                path=proton_dir,
                proton_script=proton_script,
                is_custom=True,
            )
            profile = LaunchProfile(
                game_kind="steam",
                game_name="Cyberpunk 2077",
                steam_appid=1091500,
                trainer_exe_path=str(trainer),
                runner="proton_runinprefix",
                extra_env={"CUSTOM_FLAG": "1"},
            )
            live_ws = LiveWineserver(
                pid=12345,
                wineprefix=str(compat / "pfx"),
                env={"WINEFSYNC": "1", "PROTON_USE_NTSYNC": "1"},
            )
            ws_exe = proton_dir / "files" / "bin" / "wineserver"
            ws_exe.parent.mkdir(parents=True)
            ws_exe.write_bytes(b"")
            wine_exe = proton_dir / "files" / "bin" / "wine"
            wine_exe.write_bytes(b"")
            live_ws.exe_path = ws_exe

            cmd, env = build_trainer_command_for_steam(
                profile=profile,
                trainer_exe=trainer,
                compatdata_path=compat,
                steam_root=t,
                proton=proton,
                live_ws=live_ws,
            )
            self.assertEqual(cmd, [str(wine_exe), str(trainer)])
            self.assertEqual(env["WINEFSYNC"], "1")
            self.assertEqual(env["PROTON_USE_NTSYNC"], "1")
            self.assertEqual(env["STEAM_COMPAT_DATA_PATH"], str(compat))
            self.assertEqual(env["SteamGameId"], "fling_trainer")
            self.assertEqual(env["SteamAppId"], "fling_trainer")
            self.assertEqual(env["CUSTOM_FLAG"], "1")
            self.assertIn("err+all", env["WINEDEBUG"])

            resolved_ws_proton = resolve_proton_from_live_wineserver(live_ws)
            self.assertIsNotNone(resolved_ws_proton)
            assert resolved_ws_proton is not None
            self.assertEqual(resolved_ws_proton.proton_script, proton_script)

    def test_custom_proton_zero_delay_uses_remote_debug_cmd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            proton_dir = t / "Proton"
            proton_dir.mkdir()
            proton_script = proton_dir / "proton"
            proton_script.write_text("#!/bin/sh\n")
            game = t / "MyGame.exe"
            game.write_bytes(b"MZ")
            trainer = t / "My Game Trainer.exe"
            trainer.write_bytes(b"MZ")

            proton = ProtonInstallation(
                name="Proton",
                tool_id="proton",
                path=proton_dir,
                proton_script=proton_script,
            )
            profile = LaunchProfile(
                game_kind="custom",
                game_name="MyGame",
                custom_game_exe=str(game),
                custom_prefix_path=str(t / "pfx"),
                trainer_exe_path=str(trainer),
                runner="proton_direct",
                launch_delay_seconds=0,
            )
            g_cmd, t_cmd, env, _ = build_custom_game_commands(
                profile=profile,
                trainer_exe=trainer,
                proton=proton,
                steam_root=t,
            )
            self.assertEqual(g_cmd, [str(proton_script), "run", str(game)])
            self.assertIsNone(t_cmd)
            self.assertIn("My Game Trainer.exe", env["PROTON_REMOTE_DEBUG_CMD"])

    def test_store_and_steam_wrapper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            trainer = t / "Cyberpunk 2077 Plus 45 Trainer.exe"
            trainer.write_bytes(b"MZ")

            store = ProfileStore(path=t / "profiles.json")
            profile = LaunchProfile(
                name="Cyberpunk 2077",
                game_kind="steam",
                game_name="Cyberpunk 2077",
                steam_appid=1091500,
                trainer_exe_path=str(trainer),
                stage_trainer_in_home=False,
            )
            store.upsert(profile)

            reloaded = ProfileStore(path=t / "profiles.json")
            self.assertEqual(len(reloaded.profiles), 1)
            self.assertEqual(reloaded.find_by_steam_appid(1091500).id, profile.id)

            updated_env, msg = prepare_wrapper_env(
                {"SteamAppId": "1091500"}, store=reloaded
            )
            self.assertIn("PROTON_REMOTE_DEBUG_CMD", updated_env)
            self.assertIn(trainer.name, updated_env["PROTON_REMOTE_DEBUG_CMD"])
            self.assertEqual(updated_env["PRESSURE_VESSEL_FILESYSTEMS_RW"], str(t))
            self.assertIn("Injecting FLiNG trainer", msg)

            # Test .NET detection in a Wine prefix
            pfx = t / "pfx"
            pfx.mkdir()
            self.assertFalse(check_prefix_has_dotnet(pfx))
            wpf_dll = (
                pfx
                / "drive_c/windows/Microsoft.NET/Framework64/v4.0.30319/WPF/PresentationFramework.dll"
            )
            wpf_dll.parent.mkdir(parents=True)
            wpf_dll.write_bytes(b"MZ")
            self.assertTrue(check_prefix_has_dotnet(pfx))

    def test_duplicate_trainer_launch_detection(self) -> None:
        import subprocess, sys

        with tempfile.TemporaryDirectory() as tmp:
            trainer = Path(tmp) / "UniqueTestGame v1.0 Plus 9 Trainer.exe"
            trainer.write_bytes(b"MZ")
            self.assertEqual(find_running_trainer_pids(trainer), [])
            self.assertFalse(is_trainer_already_active(trainer)[0])

            # 1. In-flight launch lock detection
            key = str(trainer.resolve())
            with _LAUNCHING_TRAINERS_LOCK:
                _LAUNCHING_TRAINERS.add(key)
            try:
                active, _ = is_trainer_already_active(trainer)
                self.assertTrue(active)
            finally:
                with _LAUNCHING_TRAINERS_LOCK:
                    _LAUNCHING_TRAINERS.discard(key)

            # 2. Live /proc process detection (by cmdline / inherited env)
            proc = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(10)", str(trainer)]
            )
            try:
                pids = find_running_trainer_pids(trainer)
                self.assertIn(proc.pid, pids)
                active, active_pids = is_trainer_already_active(trainer)
                self.assertTrue(active)
                self.assertIn(proc.pid, active_pids)
            finally:
                proc.terminate()
                proc.wait(timeout=5)

    def test_build_steam_launch_command_paths(self) -> None:
        flatpak_root = Path("/home/user/.var/app/com.valvesoftware.Steam/.local/share/Steam")
        native_root = Path("/home/user/.local/share/Steam")

        # 1. Flatpak root prefers flatpak run even when native steam is also in PATH
        cmd, method = build_steam_launch_command(
            1091500,
            steam_root=flatpak_root,
            which=lambda name: f"/usr/bin/{name}",
            flatpak_steam_checker=lambda _fp: True,
        )
        self.assertEqual(method, "flatpak")
        self.assertEqual(
            cmd,
            ["/usr/bin/flatpak", "run", "com.valvesoftware.Steam", "steam://rungameid/1091500"],
        )

        # 2. Flatpak root without flatpak Steam installed falls back to xdg-open
        cmd, method = build_steam_launch_command(
            1091500,
            steam_root=flatpak_root,
            which=lambda name: "/usr/bin/xdg-open" if name == "xdg-open" else "/usr/bin/flatpak",
            flatpak_steam_checker=lambda _fp: False,
        )
        self.assertEqual(method, "xdg-open")
        self.assertEqual(cmd, ["/usr/bin/xdg-open", "steam://rungameid/1091500"])

        # 3. Flatpak root with neither flatpak Steam nor xdg-open raises RuntimeError
        with self.assertRaises(RuntimeError):
            build_steam_launch_command(
                1091500,
                steam_root=flatpak_root,
                which=lambda _name: None,
                flatpak_steam_checker=lambda _fp: False,
            )

        # 4. Native root uses native steam binary
        cmd, method = build_steam_launch_command(
            1091500,
            steam_root=native_root,
            which=lambda name: "/usr/bin/steam" if name == "steam" else None,
            flatpak_steam_checker=lambda _fp: False,
        )
        self.assertEqual(method, "steam")
        self.assertEqual(cmd, ["/usr/bin/steam", "steam://rungameid/1091500"])

        # 5. Native root falls back to Flatpak Steam if native binary missing
        cmd, method = build_steam_launch_command(
            1091500,
            steam_root=native_root,
            which=lambda name: "/usr/bin/flatpak" if name == "flatpak" else None,
            flatpak_steam_checker=lambda _fp: True,
        )
        self.assertEqual(method, "flatpak")
        self.assertEqual(
            cmd,
            ["/usr/bin/flatpak", "run", "com.valvesoftware.Steam", "steam://rungameid/1091500"],
        )

        # 6. No launcher available raises RuntimeError
        with self.assertRaises(RuntimeError):
            build_steam_launch_command(
                1091500,
                steam_root=native_root,
                which=lambda _name: None,
                flatpak_steam_checker=lambda _fp: False,
            )

    def test_system_wine_respects_wineprefix_without_overriding_explicit_or_steam(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            game = t / "Game.exe"
            game.write_bytes(b"MZ")
            trainer = t / "Game Trainer.exe"
            trainer.write_bytes(b"MZ")
            env_pfx = t / "env_wine_pfx"
            explicit_pfx = t / "explicit_wine_pfx"

            self.assertEqual(resolve_default_wine_prefix(env={}, home=t), t / ".wine")
            self.assertEqual(
                resolve_default_wine_prefix(env={"WINEPREFIX": str(env_pfx)}, home=t),
                env_pfx.resolve(),
            )

            # System Wine without custom_prefix_path uses $WINEPREFIX
            profile_env = LaunchProfile(
                game_kind="custom",
                game_name="Game",
                custom_game_exe=str(game),
                trainer_exe_path=str(trainer),
                runner="wine",
            )
            with (
                mock.patch.dict(os.environ, {"WINEPREFIX": str(env_pfx)}, clear=False),
                mock.patch("fling_launcher.runner.shutil.which", return_value="/usr/bin/wine"),
            ):
                g_cmd, t_cmd, env, pfx = build_custom_game_commands(
                    profile=profile_env,
                    trainer_exe=trainer,
                    proton=None,
                    steam_root=None,
                )
            self.assertEqual(g_cmd, ["/usr/bin/wine", str(game)])
            self.assertEqual(t_cmd, ["/usr/bin/wine", str(trainer)])
            self.assertEqual(pfx, env_pfx.resolve())
            self.assertEqual(env["WINEPREFIX"], str(env_pfx.resolve()))

            # Explicit custom_prefix_path overrides $WINEPREFIX
            profile_explicit = LaunchProfile(
                game_kind="custom",
                game_name="Game",
                custom_game_exe=str(game),
                custom_prefix_path=str(explicit_pfx),
                trainer_exe_path=str(trainer),
                runner="wine",
            )
            with (
                mock.patch.dict(os.environ, {"WINEPREFIX": str(env_pfx)}, clear=False),
                mock.patch("fling_launcher.runner.shutil.which", return_value="/usr/bin/wine"),
            ):
                _, _, env2, pfx2 = build_custom_game_commands(
                    profile=profile_explicit,
                    trainer_exe=trainer,
                    proton=None,
                    steam_root=None,
                )
            self.assertEqual(pfx2, explicit_pfx.resolve())
            self.assertEqual(env2["WINEPREFIX"], str(explicit_pfx.resolve()))


class TestPathsAndEnvironment(unittest.TestCase):
    def test_xdg_resolution_and_legacy_backwards_compatibility(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            # Defaults when unset
            self.assertEqual(get_config_dir(env={}, home=home), home / ".config/fling-launcher")
            self.assertEqual(get_data_dir(env={}, home=home), home / ".local/share/fling-launcher")
            self.assertEqual(get_default_bin_dir(home=home), home / ".local/bin")

            # Relative XDG paths are ignored per XDG Base Directory Specification
            self.assertEqual(
                get_config_dir(env={"XDG_CONFIG_HOME": "relative/cfg"}, home=home),
                home / ".config/fling-launcher",
            )
            self.assertEqual(
                get_data_dir(env={"XDG_DATA_HOME": "relative/data"}, home=home),
                home / ".local/share/fling-launcher",
            )

            # Custom absolute XDG paths used when no legacy dir exists
            custom_cfg = home / "xdg_cfg"
            custom_data = home / "xdg_data"
            env = {"XDG_CONFIG_HOME": str(custom_cfg), "XDG_DATA_HOME": str(custom_data)}
            self.assertEqual(get_config_dir(env=env, home=home), custom_cfg / "fling-launcher")
            self.assertEqual(get_data_dir(env=env, home=home), custom_data / "fling-launcher")

            # Existing legacy dir stays accessible if custom XDG dir doesn't exist yet
            legacy_cfg = home / ".config/fling-launcher"
            legacy_data = home / ".local/share/fling-launcher"
            legacy_cfg.mkdir(parents=True)
            legacy_data.mkdir(parents=True)
            self.assertEqual(get_config_dir(env=env, home=home), legacy_cfg)
            self.assertEqual(get_data_dir(env=env, home=home), legacy_data)

            # Once custom XDG app dir exists, it takes precedence
            (custom_cfg / "fling-launcher").mkdir(parents=True)
            (custom_data / "fling-launcher").mkdir(parents=True)
            self.assertEqual(get_config_dir(env=env, home=home), custom_cfg / "fling-launcher")
            self.assertEqual(get_data_dir(env=env, home=home), custom_data / "fling-launcher")

    def test_resolve_downloads_dir_localized_and_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            localized = home / "Descargas"
            localized.mkdir()
            self.assertEqual(
                resolve_downloads_dir(special_dir=str(localized), home=home),
                localized,
            )
            # Missing special dir falls back to ~/Downloads if present, else home
            self.assertEqual(
                resolve_downloads_dir(special_dir=str(home / "Missing"), home=home),
                home,
            )
            en_downloads = home / "Downloads"
            en_downloads.mkdir()
            self.assertEqual(resolve_downloads_dir(special_dir=None, home=home), en_downloads)

    def test_subprocess_env_restores_original_gtk_theme(self) -> None:
        prev = get_original_gtk_theme()
        try:
            register_original_gtk_theme("Example-Dark")
            env = build_subprocess_env({"PATH": "/usr/bin"})
            self.assertEqual(env["GTK_THEME"], "Example-Dark")

            # Explicit GTK_THEME in base_env is not overwritten
            env_explicit = build_subprocess_env({"GTK_THEME": "Custom-Light"})
            self.assertEqual(env_explicit["GTK_THEME"], "Custom-Light")
        finally:
            register_original_gtk_theme(prev)


class TestAppSettingsStore(unittest.TestCase):
    def test_settings_defaults_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            store = SettingsStore(path=settings_path)
            self.assertEqual(store.settings.color_scheme, "system")
            self.assertEqual(store.settings.ui_style, "liquid_glass")
            self.assertTrue(store.settings.show_window_controls)
            self.assertEqual(store.settings.default_launch_delay_seconds, 5)
            self.assertFalse(store.settings.default_auto_close_trainer)
            self.assertTrue(store.settings.default_stage_trainer_in_home)

            updated = AppSettings(
                color_scheme="dark",
                ui_style="breeze",
                show_window_controls=False,
                default_launch_delay_seconds=12,
                default_auto_close_trainer=True,
                default_stage_trainer_in_home=False,
            )
            store.save(updated)

            reloaded = SettingsStore(path=settings_path)
            self.assertEqual(reloaded.settings.color_scheme, "dark")
            self.assertEqual(reloaded.settings.ui_style, "breeze")
            self.assertFalse(reloaded.settings.show_window_controls)
            self.assertEqual(reloaded.settings.default_launch_delay_seconds, 12)
            self.assertTrue(reloaded.settings.default_auto_close_trainer)
            self.assertFalse(reloaded.settings.default_stage_trainer_in_home)

    def test_settings_sanitizes_invalid_values_and_corrupt_json(self) -> None:
        sanitized = AppSettings.from_dict(
            {
                "color_scheme": "sepia",
                "ui_style": "unknown",
                "default_launch_delay_seconds": 999,
            }
        )
        self.assertEqual(sanitized.color_scheme, "system")
        self.assertEqual(sanitized.ui_style, "liquid_glass")
        self.assertEqual(sanitized.default_launch_delay_seconds, 60)

        with tempfile.TemporaryDirectory() as tmp:
            bad_path = Path(tmp) / "settings.json"
            bad_path.write_text("{not valid json", encoding="utf-8")
            store = SettingsStore(path=bad_path)
            self.assertEqual(store.settings, AppSettings())


if __name__ == "__main__":
    unittest.main()
