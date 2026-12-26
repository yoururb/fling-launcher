"""Persistent profile storage (~/.config/fling-launcher/profiles.json)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from .models import LaunchProfile

DEFAULT_CONFIG_DIR = Path.home() / ".config/fling-launcher"
DEFAULT_PROFILES_FILE = DEFAULT_CONFIG_DIR / "profiles.json"


class ProfileStore:
    """Loads and saves Trainer <-> Game launch profiles."""

    def __init__(self, path: Path = DEFAULT_PROFILES_FILE) -> None:
        self.path = path
        self.profiles: list[LaunchProfile] = []
        self.load()

    def load(self) -> list[LaunchProfile]:
        if not self.path.is_file():
            self.profiles = []
            return self.profiles
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.profiles = []
            return self.profiles

        items = raw.get("profiles", []) if isinstance(raw, dict) else []
        self.profiles = [
            LaunchProfile.from_dict(item) for item in items if isinstance(item, dict)
        ]
        return self.profiles

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "profiles": [p.to_dict() for p in self.profiles],
        }
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def upsert(self, profile: LaunchProfile) -> LaunchProfile:
        for idx, existing in enumerate(self.profiles):
            if existing.id == profile.id:
                self.profiles[idx] = profile
                self.save()
                return profile
        self.profiles.insert(0, profile)
        self.save()
        return profile

    def delete(self, profile_id: str) -> bool:
        before = len(self.profiles)
        self.profiles = [p for p in self.profiles if p.id != profile_id]
        if len(self.profiles) != before:
            self.save()
            return True
        return False

    def get(self, profile_id: str) -> Optional[LaunchProfile]:
        for p in self.profiles:
            if p.id == profile_id:
                return p
        return None

    def find_by_steam_appid(self, appid: int) -> Optional[LaunchProfile]:
        for p in self.profiles:
            if p.game_kind == "steam" and p.steam_appid == appid:
                return p
        return None
