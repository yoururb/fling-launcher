"""FLiNG trainer archive extraction, filename metadata parsing, and fuzzy game matching."""

from __future__ import annotations

import difflib
import hashlib
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Iterable, Optional

from .models import SteamGame, TrainerMetadata
from .paths import get_trainers_cache_dir

SUPPORTED_ARCHIVE_EXTS = {".zip", ".rar", ".7z"}
SUPPORTED_TRAINER_EXTS = {".exe", ".zip", ".rar", ".7z"}

IGNORED_EXE_NAMES = {
    "unins000.exe",
    "uninstall.exe",
    "dxsetup.exe",
    "vcredist_x64.exe",
    "vcredist_x86.exe",
    "vc_redist.x64.exe",
    "vc_redist.x86.exe",
}

TRAINERS_CACHE_DIR = get_trainers_cache_dir()


def parse_fling_filename(filename: str) -> tuple[str, Optional[str], Optional[int]]:
    """Parse a FLiNG trainer filename into (detected_game, version, cheat_count).

    Handles common flingtrainer.com naming patterns such as:
    - "Cyberpunk 2077 v2.0-v2.2 Plus 45 Trainer.exe"
    - "ELDEN.RING.v1.02-v1.16.Plus.40.Trainer-FLiNG.zip"
    - "Hogwarts Legacy Early Access Plus 44 Trainer (Updated 2024.06.06).exe"
    - "Resident Evil 4 v20230324 Plus 28 Trainer.exe"
    """
    stem = Path(filename).stem
    # Remove trailing -FLiNG / (FLiNG) / Updated annotations
    cleaned = re.sub(r"[\s._-]*\(?(?:updated|update)[^)]*\)?", "", stem, flags=re.IGNORECASE)
    cleaned = re.sub(r"[\s._-]+FLiNG\b.*$", "", cleaned, flags=re.IGNORECASE)

    # Convert dots/underscores used as spaces ONLY when spaces are absent
    if " " not in cleaned and ("." in cleaned or "_" in cleaned):
        # Preserve version dots like v1.02 by replacing dots not between digits
        cleaned = cleaned.replace("_", " ")
        cleaned = re.sub(r"(?<!\d)\.(?!\d)", " ", cleaned)
        cleaned = re.sub(r"(?<=\d)\.(?=[A-Za-z])", " ", cleaned)
        cleaned = re.sub(r"(?<=[A-Za-z])\.(?=\d)", " ", cleaned)

    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    cheat_count: Optional[int] = None
    m_plus = re.search(r"\b(?:Plus|\+)\s*(\d+)\s*Trainer\b", cleaned, flags=re.IGNORECASE)
    if m_plus:
        cheat_count = int(m_plus.group(1))
        before_plus = cleaned[: m_plus.start()].strip(" -_")
    else:
        before_plus = re.sub(r"\bTrainer\b.*$", "", cleaned, flags=re.IGNORECASE).strip(" -_")

    version: Optional[str] = None
    # Match version ranges like "v1.0-v2.2", "v1.0.4+", "v20240606", "Build 12345", "Early Access"
    version_pattern = re.compile(
        r"\b("
        r"v\d[\w.+-]*(?:\s*[-~to]+\s*v?\d[\w.+-]*)?"
        r"|Build\s*\d[\w.+-]*"
        r"|Early\s+Access(?:\s+v?\d[\w.+-]*)?"
        r")\s*$",
        flags=re.IGNORECASE,
    )
    m_ver = version_pattern.search(before_plus)
    if m_ver:
        version = m_ver.group(1).strip()
        detected_game = before_plus[: m_ver.start()].strip(" -_")
    else:
        detected_game = before_plus.strip(" -_")

    if not detected_game:
        detected_game = stem
    return detected_game, version, cheat_count


def _safe_slug(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return slug[:64] or "trainer"


def _file_fingerprint(path: Path) -> str:
    st = path.stat()
    h = hashlib.sha256()
    h.update(str(path.resolve()).encode("utf-8"))
    h.update(f"{st.st_size}:{st.st_mtime_ns}".encode("utf-8"))
    return h.hexdigest()[:12]


def _extract_archive(archive_path: Path, dest_dir: Path) -> None:
    ext = archive_path.suffix.lower()
    dest_dir.mkdir(parents=True, exist_ok=True)

    if ext == ".zip":
        with zipfile.ZipFile(archive_path, "r") as zf:
            # Guard against zip-slip path traversal
            dest_resolved = dest_dir.resolve()
            for info in zf.infolist():
                target = (dest_dir / info.filename).resolve()
                if not str(target).startswith(str(dest_resolved)):
                    raise ValueError(f"Unsafe archive entry path: {info.filename}")
            zf.extractall(dest_dir)
        return

    if ext == ".rar":
        if shutil.which("unrar"):
            subprocess.run(
                ["unrar", "x", "-o+", "-y", str(archive_path), str(dest_dir) + os.sep],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            return
        if shutil.which("7z"):
            subprocess.run(
                ["7z", "x", "-y", f"-o{dest_dir}", str(archive_path)],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            return
        if shutil.which("bsdtar"):
            subprocess.run(
                ["bsdtar", "-xf", str(archive_path), "-C", str(dest_dir)],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            return
        raise RuntimeError(
            "Cannot extract .rar archive: install 'unrar', '7z' (p7zip), or 'bsdtar'."
        )

    if ext == ".7z":
        if shutil.which("7z"):
            subprocess.run(
                ["7z", "x", "-y", f"-o{dest_dir}", str(archive_path)],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            return
        if shutil.which("bsdtar"):
            subprocess.run(
                ["bsdtar", "-xf", str(archive_path), "-C", str(dest_dir)],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            return
        raise RuntimeError("Cannot extract .7z archive: install '7z' (p7zip) or 'bsdtar'.")

    raise ValueError(f"Unsupported archive format: {ext}")


def _rank_trainer_exe(path: Path) -> tuple[int, int, str]:
    name = path.name.lower()
    is_trainer = 0 if ("trainer" in name or "fling" in name) else 1
    depth = len(path.parts)
    return (is_trainer, depth, name)


def stage_trainer_in_home(
    exe_path: Path, cache_root: Optional[Path] = None
) -> Path:
    """Ensure the trainer .exe lives inside $HOME so Steam's Pressure Vessel can always access it."""
    target_cache = get_trainers_cache_dir() if cache_root is None else cache_root
    home = Path.home().resolve()
    resolved = exe_path.resolve()
    try:
        resolved.relative_to(home)
        return resolved  # Already inside $HOME
    except ValueError:
        pass

    dest_dir = target_cache / f"{_safe_slug(resolved.stem)}-{_file_fingerprint(resolved)}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_exe = dest_dir / resolved.name
    if not dest_exe.is_file() or dest_exe.stat().st_size != resolved.stat().st_size:
        shutil.copy2(resolved, dest_exe)
    return dest_exe


def inspect_trainer_path(
    source_path: Path,
    cache_root: Optional[Path] = None,
    stage_outside_home: bool = True,
) -> TrainerMetadata:
    """Inspect a selected trainer (.exe or .zip/.rar/.7z), extract if needed, and parse metadata."""
    target_cache = get_trainers_cache_dir() if cache_root is None else cache_root
    source = source_path.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Trainer file not found: {source}")

    ext = source.suffix.lower()
    if ext not in SUPPORTED_TRAINER_EXTS:
        raise ValueError(
            f"Unsupported trainer file type '{ext}'. Expected .exe, .zip, .rar, or .7z."
        )

    extracted_dir: Optional[Path] = None
    available_exes: list[Path] = []

    if ext in SUPPORTED_ARCHIVE_EXTS:
        fp = _file_fingerprint(source)
        extracted_dir = target_cache / f"{_safe_slug(source.stem)}-{fp}"
        marker = extracted_dir / ".extracted_ok"
        if not marker.is_file():
            if extracted_dir.exists():
                shutil.rmtree(extracted_dir)
            _extract_archive(source, extracted_dir)
            marker.write_text(str(source), encoding="utf-8")

        for candidate in extracted_dir.rglob("*"):
            if (
                candidate.is_file()
                and candidate.suffix.lower() == ".exe"
                and candidate.name.lower() not in IGNORED_EXE_NAMES
            ):
                available_exes.append(candidate)

        if not available_exes:
            raise ValueError(f"No .exe trainer found inside archive: {source.name}")

        available_exes.sort(key=_rank_trainer_exe)
        exe_path = available_exes[0]
    else:
        exe_path = stage_trainer_in_home(source, target_cache) if stage_outside_home else source
        available_exes = [exe_path]

    detected_game, version, cheat_count = parse_fling_filename(exe_path.name)
    # Fallback to archive filename if the inner exe had a generic name like "Trainer.exe"
    if detected_game.lower() in {"trainer", "fling", "start"} and ext in SUPPORTED_ARCHIVE_EXTS:
        detected_game, version, cheat_count = parse_fling_filename(source.name)

    return TrainerMetadata(
        source_path=source,
        exe_path=exe_path,
        display_name=exe_path.stem,
        detected_game=detected_game,
        version=version,
        cheat_count=cheat_count,
        extracted_dir=extracted_dir,
        available_exes=available_exes,
    )


def _normalize_title(text: str) -> str:
    text = text.lower()
    text = text.replace("™", "").replace("®", "").replace("©", "")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def score_game_match(detected_game: str, game_name: str) -> float:
    """Compute a [0.0, 1.0] similarity score between a trainer's parsed game title and a game name."""
    a = _normalize_title(detected_game)
    b = _normalize_title(game_name)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
        return 0.85 + 0.14 * (len(shorter) / max(len(longer), 1))

    tokens_a = set(a.split())
    tokens_b = set(b.split())
    overlap = len(tokens_a & tokens_b) / max(len(tokens_a | tokens_b), 1)
    seq = difflib.SequenceMatcher(None, a, b).ratio()
    return 0.55 * seq + 0.45 * overlap


def find_best_matching_games(
    detected_game: str, games: Iterable[SteamGame], threshold: float = 0.48
) -> list[tuple[SteamGame, float]]:
    """Return SteamGames sorted by descending match quality against `detected_game`."""
    scored: list[tuple[SteamGame, float]] = []
    for game in games:
        score = score_game_match(detected_game, game.name)
        if score >= threshold:
            scored.append((game, score))
    scored.sort(key=lambda pair: (-pair[1], not pair[0].has_prefix, pair[0].name.lower()))
    return scored
