#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

# Resolve XDG base directories per the XDG Base Directory Specification
# (ignore relative values and fall back to standard defaults).
if [[ -n "${XDG_DATA_HOME:-}" && "${XDG_DATA_HOME}" == /* ]]; then
    DATA_DIR="${XDG_DATA_HOME}"
else
    DATA_DIR="$HOME/.local/share"
fi

if [[ -n "${XDG_CONFIG_HOME:-}" && "${XDG_CONFIG_HOME}" == /* ]]; then
    CONFIG_DIR="${XDG_CONFIG_HOME}"
else
    CONFIG_DIR="$HOME/.config"
fi

# Standard user executable directory (overridable via BIN_DIR for custom/test installs)
BIN_DIR="${BIN_DIR:-$HOME/.local/bin}"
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
                      copying the package into $XDG_DATA_HOME/fling-launcher/app
  --uninstall         Remove installed launchers, desktop entries, icon, and app copy
                      (preserves saved pairings in $XDG_CONFIG_HOME/fling-launcher and
                       extracted trainers/prefixes in $XDG_DATA_HOME/fling-launcher)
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

python_meets_version() {
    "$1" -c 'import sys; assert sys.version_info >= (3, 10)' 2>/dev/null
}

python_has_gtk_adw() {
    "$1" -c 'import gi; gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")' 2>/dev/null
}

if [[ "$MODE" == "uninstall" ]]; then
    rm -f "$BIN_DIR/fling-launcher" "$BIN_DIR/fling-wrap"
    rm -f "$APPLICATIONS_DIR/fling-launcher.desktop" "$APPLICATIONS_DIR/steam_app_fling_trainer.desktop"
    rm -f "$ICON_DIR/fling-trainer.svg"
    rm -rf "$APP_DIR"
    refresh_caches
    echo "Uninstalled FLiNG Launcher."
    echo "Your saved profiles ($CONFIG_DIR/fling-launcher) and trainers/prefixes ($DATA_DIR/fling-launcher) were preserved."
    exit 0
fi

# Honor explicit PYTHON override; otherwise prefer a Python >= 3.10 with GTK4/Libadwaita
# bindings (avoiding accidentally baking an active virtualenv/conda python3 without `gi`).
if [[ -n "${PYTHON:-}" ]]; then
    PYTHON_BIN="$PYTHON"
else
    PATH_PYTHON="$(command -v python3 || true)"
    PYTHON_BIN="$PATH_PYTHON"
    if [[ -n "$PATH_PYTHON" ]] && ! python_has_gtk_adw "$PATH_PYTHON"; then
        if [[ -x /usr/bin/python3 && "$PATH_PYTHON" != "/usr/bin/python3" ]] \
            && python_meets_version /usr/bin/python3 \
            && python_has_gtk_adw /usr/bin/python3; then
            echo "Note: $PATH_PYTHON lacks GTK4/Libadwaita bindings; using system Python /usr/bin/python3 instead." >&2
            PYTHON_BIN="/usr/bin/python3"
        fi
    elif [[ -z "$PYTHON_BIN" && -x /usr/bin/python3 ]]; then
        PYTHON_BIN="/usr/bin/python3"
    fi
fi

if [[ -z "$PYTHON_BIN" ]]; then
    echo "Error: python3 was not found in PATH." >&2
    exit 1
fi

if ! python_meets_version "$PYTHON_BIN"; then
    echo "Error: Python 3.10 or newer is required (found $("$PYTHON_BIN" --version 2>&1))." >&2
    exit 1
fi

if ! python_has_gtk_adw "$PYTHON_BIN"; then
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

# Escape '&', '\', and '|' for safe sed replacement in .desktop Exec= lines
ESCAPED_EXEC="${BIN_DIR//\\/\\\\}"
ESCAPED_EXEC="${ESCAPED_EXEC//&/\\&}"
ESCAPED_EXEC="${ESCAPED_EXEC//|/\\|}"

sed "s|^Exec=fling-launcher$|Exec=$ESCAPED_EXEC/fling-launcher|" \
    "$SCRIPT_DIR/assets/desktop/fling-launcher.desktop" \
    > "$APPLICATIONS_DIR/fling-launcher.desktop"

sed "s|^Exec=fling-launcher$|Exec=$ESCAPED_EXEC/fling-launcher|" \
    "$SCRIPT_DIR/assets/desktop/steam_app_fling_trainer.desktop" \
    > "$APPLICATIONS_DIR/steam_app_fling_trainer.desktop"

refresh_caches

echo "Installed FLiNG Launcher to $BIN_DIR"
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
    echo "Note: $BIN_DIR is not currently in your PATH. Add it to your shell profile to run 'fling-launcher' directly."
fi
