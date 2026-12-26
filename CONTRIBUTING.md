# Contributing to FLiNG Launcher

Contributions, bug reports, and feature suggestions are welcome!

## Development Setup

1. Clone the repository and install system GTK4 / Libadwaita bindings for Python (see the [README](README.md#requirements) for distro-specific package names).
2. Optionally install in editable mode so `~/.local/bin/fling-launcher` points directly at your checkout:

   ```bash
   ./install.sh --editable
   ```

3. Run the test suite:

   ```bash
   python3 -m unittest discover -s tests -v
   ```

## Guidelines

- Keep core logic (`steam.py`, `trainers.py`, `runner.py`, `store.py`, `wrapper.py`) free of GTK imports so the test suite can run cleanly in headless CI environments.
- Avoid hardcoding user-specific paths or distro-specific assumptions; prefer `Path.home()`, XDG directories, and `shutil.which()`.
- Add or update unit tests in `tests/` when changing parsing, Steam discovery, runner command construction, or wrapper behavior.
- Keep pull requests focused and include a brief summary of what changed and how it was tested.
