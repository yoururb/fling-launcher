<p align="center">
  <img src="assets/icons/fling-trainer.svg" alt="FLiNG Launcher icon" width="96" height="96">
</p>

<h1 align="center">FLiNG Launcher for Linux</h1>

<p align="center">
  A native GTK4 / Libadwaita Linux application for pairing <a href="https://flingtrainer.com">FLiNG trainers</a> with Steam (Proton) or standalone Windows games and launching both in the exact same Wine/Proton prefix and <code>wineserver</code>.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/platform-Linux-informational?logo=linux&logoColor=white" alt="Linux">
  <img src="https://img.shields.io/badge/python-3.10%2B-blue?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/UI-GTK4%20%2F%20Libadwaita-3584e4?logo=gnome&logoColor=white" alt="GTK4 / Libadwaita">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT License">
</p>

> [!NOTE]
> **Disclaimer:** FLiNG Launcher is an independent, unofficial open-source utility and is not affiliated with FLiNG, Valve, or Steam. It does not bundle, host, or download trainers. Please use trainers responsibly and only in single-player / offline games.

---

## Features

- **Direct FLiNG Trainer Support (`.exe`, `.zip`, `.rar`, `.7z`)**
  - Browse or drag-and-drop a trainer file anywhere onto the window.
  - Automatically extracts `.zip`, `.rar`, and `.7z` archives into `~/.local/share/fling-launcher/trainers/` with safe path-traversal checks and multi-executable selection.
  - Parses FLiNG filename metadata (game title, supported version, cheat count) and auto-matches installed Steam games.
- **Automatic Steam & Proton Discovery**
  - Scans native, XDG (`$XDG_DATA_HOME/Steam`), Flatpak, and Snap Steam installations, all library folders (`libraryfolders.vdf`), `appmanifest_*.acf`, Non-Steam shortcuts (`shortcuts.vdf`), `CompatToolMapping`, and `compatdata/<appid>/config_info`.
  - Automatically detects installed Valve Proton and custom compatibility tools (such as GE-Proton) across user and system `compatibilitytools.d` directories.
- **Live Wineserver & Prefix Matching**
  - Launches Steam games via native Steam, Flatpak Steam (`flatpak run com.valvesoftware.Steam`), or `xdg-open`, discovers the active Proton `wineserver` in `/proc`, mirrors its sync protocol environment variables (`fsync`/`esync`/`ntsync`), and runs the trainer inside that exact prefix (or optionally via `protontricks-launch`).
  - Includes **Trainer Only** mode to attach to a game that is already running, plus duplicate-launch protection.
  - Assigns trainers a dedicated `WM_CLASS` (`steam_app_fling_trainer`) so Linux docks display them as their own icon rather than grouping them under the game window.
- **One-Click `.NET` Runtime Installer**
  - Modern FLiNG WPF trainers often exit immediately under Wine-Mono (`CoGetContextToken`). FLiNG Launcher detects whether `.NET Framework 4.x` is installed in the target prefix and offers a one-click **Install .NET Runtime** action (`dotnet48`, `wininet`, `vcrun2019` via `winetricks`).
- **Standalone / Non-Steam Windows Games**
  - Pair any local Windows `.exe` (GOG, Epic, Lutris, DRM-free) with a trainer using **Proton**, **UMU (`umu-run`)**, or **System Wine** in a shared prefix.
- **Optional Steam Launch Option (`fling-wrap %command%`)**
  - Add `fling-wrap %command%` to a Steam game's Launch Options to have Steam/Proton automatically co-launch the paired trainer inside Pressure Vessel via `PROTON_REMOTE_DEBUG_CMD`.
- **Built-In Settings Tab & Theme Switcher**
  - Live **System / Light / Dark** color scheme switching, two distinct interface styles (**Liquid Glass** and **Breeze**), and a **Show Window Controls** toggle (on by default for GNOME/KDE/XFCE/SteamOS Desktop, optional to hide on tiling window managers; `Ctrl+Q` always quits).
  - Persistent settings and profiles follow the XDG Base Directory Specification (`$XDG_CONFIG_HOME/fling-launcher` and `$XDG_DATA_HOME/fling-launcher`, defaulting to `~/.config/fling-launcher` and `~/.local/share/fling-launcher`).

---

## Requirements

### Core Requirements

- **Linux** with Steam (native or Flatpak) and/or Wine
- **Python 3.10+**
- **GTK4**, **Libadwaita**, and **PyGObject** (`gi`)

Install the GUI bindings with your distribution's package manager:

<details>
<summary><strong>Arch Linux / CachyOS / SteamOS</strong></summary>

```bash
sudo pacman -S python-gobject gtk4 libadwaita
```

</details>

<details>
<summary><strong>Fedora</strong></summary>

```bash
sudo dnf install python3-gobject gtk4 libadwaita
```

</details>

<details>
<summary><strong>Ubuntu / Debian / Pop!_OS</strong></summary>

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
```

</details>

### Optional Dependencies

| Tool | Purpose |
| --- | --- |
| `winetricks` | Required for the one-click **Install .NET Runtime** button (`dotnet48` + `wininet` + `vcrun2019`) |
| `unrar`, `7z` (`p7zip`), or `bsdtar` | Extracting `.rar` and `.7z` trainer archives (`.zip` works out of the box) |
| `vdf` (`pip install vdf` / `python-vdf`) | Reading binary Steam Non-Steam `shortcuts.vdf` files (text VDF/ACF uses a built-in fallback) |
| `protontricks` | Optional `protontricks-launch` backend |
| `umu-run` | Optional UMU Launcher backend for standalone `.exe` games |

---

## Installation

Clone the repository and run the user-space installer (no `sudo` required):

```bash
git clone https://github.com/yoururb/fling-launcher.git
cd fling-launcher
./install.sh
```

This installs:
- `fling-launcher` and `fling-wrap` into `~/.local/bin/`
- Desktop entries (`fling-launcher.desktop` and `steam_app_fling_trainer.desktop`) into `~/.local/share/applications/`
- Application icon (`fling-trainer.svg`) into `~/.local/share/icons/hicolor/scalable/apps/`

> [!TIP]
> Make sure `~/.local/bin` is in your `PATH`. Developers can pass `./install.sh --editable` to run directly from the git checkout, or `./install.sh --uninstall` to remove installed files while keeping saved pairings and extracted trainers.

---

## Usage

### Desktop App

Launch **FLiNG Launcher** from your application launcher (GNOME, KDE, rofi, wofi, walker) or from a terminal:

```bash
fling-launcher
```

1. Select or drag-and-drop a FLiNG trainer (`.exe`, `.zip`, `.rar`, or `.7z`).
2. Confirm the auto-matched Steam game, pick one from your Steam Library, or choose a standalone `.exe`.
3. Click **Launch Game + Trainer** (or **Trainer Only** if the game is already running).

### CLI Utilities

```bash
# List detected Steam games, Proton installations, and prefix status
fling-launcher --list-games

# Inspect a trainer file or archive and print parsed metadata
fling-launcher --trainer ~/Downloads/"Cyberpunk 2077 v2.0 Plus 45 Trainer.zip"
```

### Steam Launch Option (`fling-wrap`)

Save a pairing for a Steam game in FLiNG Launcher, then set the game's Launch Options in Steam (**Properties → General → Launch Options**) to:

```text
fling-wrap %command%
```

When you click **Play** in Steam, `fling-wrap` looks up the saved pairing for `$SteamAppId` and injects `PROTON_REMOTE_DEBUG_CMD` so Proton launches the trainer inside the same Pressure Vessel container and `wineserver`.

---

## Troubleshooting & Wayland Notes

- **Trainer closes immediately after launch:** Modern FLiNG trainers use WPF / .NET Framework 4.x and crash under Wine-Mono with `CoGetContextToken`. Close the game, click **Install .NET Runtime** in FLiNG Launcher (requires `winetricks`), wait for installation to complete, and launch again.
- **No Proton prefix yet:** Launch the Steam game once normally with Proton enabled so Steam initializes `compatdata/<appid>/pfx`.
- **Wayland / Hyprland:** FLiNG trainers run as Windows GUI apps under XWayland (or Proton's Wayland driver if enabled). Click toggles directly in the trainer window or use keyboard hotkeys when the trainer/Wine session has focus.
- **Logs:** Expand **Launch Log & Diagnostics** in the app or inspect `~/.local/share/fling-launcher/last_launch.log`.

---

## Development

Run the automated test suite (no GTK display required):

```bash
python3 -m unittest discover -s tests -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines on submitting issues and pull requests.

---

## AI Disclosure

This project was developed with substantial assistance from AI coding assistants, including code generation, GTK4/Libadwaita UI styling, automated tests, and documentation. All changes were directed, reviewed, and tested on Linux by the maintainer.

---

## License

Licensed under the [MIT License](LICENSE).
