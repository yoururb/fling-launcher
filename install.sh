#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${XDG_BIN_HOME:-$HOME/.local/bin}"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}"
APP_DIR="$DATA_DIR/fling-launcher/app"
APPLICATIONS_DIR="$DATA_DIR/applications"
ICON_DIR="$DATA_DIR/icons/hicolor/scalable/apps"

MODE="install"
EDITABLE=0

usage() {
    cat <<'EOF'
Usage: ./install.sh [OPTIONS]

Install FLiNG Launcher for the current user (no root required).

Options:
  --editable, --dev   Run directly from this repository checkout instead of
                      copying the package into ~/.local/share/fling-launcher/app
  --uninstall         Remove installed launchers, desktop entries, icon, and app copy
                      (preserves saved pairings in ~/.config/fling-launcher and
                       extracted trainers/prefixes in ~/.local/share/fling-launcher)
  -h, --help          Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --editable|--dev)
            EDITABLE=1
            shift
            ;;
        --uninstall)
            MODE="uninstall"
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 1
            ;;
    esac
done

refresh_caches() {
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -f -t "$DATA_DIR/icons/hicolor" >/dev/null 2>&1 || true
    fi
}

if [[ "$MODE" == "uninstall" ]]; then
    rm -f "$BIN_DIR/fling-launcher" "$BIN_DIR/fling-wrap"
    rm -f "$APPLICATIONS_DIR/fling-launcher.desktop" "$APPLICATIONS_DIR/steam_app_fling_trainer.desktop"
    rm -f "$ICON_DIR/fling-trainer.svg"
    rm -rf "$APP_DIR"
    refresh_caches
    echo "Uninstalled FLiNG Launcher."
    echo "Your saved profiles (~/.config/fling-launcher) and trainers/prefixes (~/.local/share/fling-launcher) were preserved."
    exit 0
fi

PYTHON_BIN="${PYTHON:-$(command -v python3 || true)}"
if [[ -z "$PYTHON_BIN" ]]; then
    echo "Error: python3 was not found in PATH." >&2
    exit 1
fi

if ! "$PYTHON_BIN" -c 'import sys; assert sys.version_info >= (3, 10)' 2>/dev/null; then
    echo "Error: Python 3.10 or newer is required (found $("$PYTHON_BIN" --version 2>&1))." >&2
    exit 1
fi

if ! "$PYTHON_BIN" -c 'import gi; gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")' 2>/dev/null; then
    echo "Warning: GTK4 / Libadwaita PyGObject bindings were not detected for $PYTHON_BIN." >&2
    echo "Install python-gobject, gtk4, and libadwaita from your distribution packages before launching the GUI." >&2
fi

mkdir -p "$BIN_DIR" "$APPLICATIONS_DIR" "$ICON_DIR"

if [[ "$EDITABLE" -eq 1 ]]; then
    PACKAGE_ROOT="$SCRIPT_DIR"
else
    rm -rf "$APP_DIR"
    mkdir -p "$APP_DIR"
    cp -r "$SCRIPT_DIR/fling_launcher" "$APP_DIR/"
    find "$APP_DIR" -type d -name "__pycache__" -exec rm -rf {} +
    PACKAGE_ROOT="$APP_DIR"
fi

cat > "$BIN_DIR/fling-launcher" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="$PACKAGE_ROOT\${PYTHONPATH:+:\$PYTHONPATH}"
exec "$PYTHON_BIN" -m fling_launcher "\$@"
EOF
chmod +x "$BIN_DIR/fling-launcher"

cat > "$BIN_DIR/fling-wrap" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="$PACKAGE_ROOT\${PYTHONPATH:+:\$PYTHONPATH}"
exec "$PYTHON_BIN" -m fling_launcher.wrapper "\$@"
EOF
chmod +x "$BIN_DIR/fling-wrap"

install -m 644 "$SCRIPT_DIR/assets/icons/fling-trainer.svg" "$ICON_DIR/fling-trainer.svg"

sed "s|^Exec=fling-launcher$|Exec=$BIN_DIR/fling-launcher|" \
    "$SCRIPT_DIR/assets/desktop/fling-launcher.desktop" \
    > "$APPLICATIONS_DIR/fling-launcher.desktop"

sed "s|^Exec=fling-launcher$|Exec=$BIN_DIR/fling-launcher|" \
    "$SCRIPT_DIR/assets/desktop/steam_app_fling_trainer.desktop" \
    > "$APPLICATIONS_DIR/steam_app_fling_trainer.desktop"

refresh_caches

echo "Installed FLiNG Launcher to $BIN_DIR"
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
    echo "Note: $BIN_DIR is not currently in your PATH. Add it to your shell profile to run 'fling-launcher' directly."
fi
