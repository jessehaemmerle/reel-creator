"""Locations and settings.

Secrets (API tokens) come from the environment first and from the config
file second; the config file is written with mode 0600.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path

ENV_KEYS = {
    "ig_access_token": "IG_ACCESS_TOKEN",
    "ig_user_id": "IG_USER_ID",
    "apify_token": "APIFY_TOKEN",
}

DEFAULTS = {
    "provider": "auto",
    "language": "de",
    "graph_api_version": "v27.0",
    "apify_actor": "apify~instagram-hashtag-scraper",
    "claude_model": "claude-opus-5-6",
}

SECRET_KEYS = ("ig_access_token", "apify_token")


def data_home() -> Path:
    """Where research, ideas and projects live (user-visible folder)."""
    return Path(os.environ.get("REEL_CREATOR_HOME") or Path.home() / "ReelCreator")


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "reel-creator" / "config.json"


def research_dir() -> Path:
    return data_home() / "recherche"


def ideas_dir() -> Path:
    return data_home() / "ideen"


def projects_dir() -> Path:
    return data_home() / "projekte"


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    path = config_path()
    if path.is_file():
        try:
            cfg.update(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    for key, env in ENV_KEYS.items():
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    return cfg


def save_config(values: dict) -> Path:
    """Merge ``values`` into the config file. Empty strings remove a key."""
    path = config_path()
    current: dict = {}
    if path.is_file():
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            current = {}
    for key, value in values.items():
        if value in ("", None):
            current.pop(key, None)
        else:
            current[key] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(current, fh, indent=2, ensure_ascii=False)
    os.chmod(path, 0o600)
    return path


def public_config() -> dict:
    """Config for display: secrets are reduced to "is it set"."""
    cfg = load_config()
    out = {k: v for k, v in cfg.items() if k not in SECRET_KEYS}
    for key in SECRET_KEYS:
        out[key + "_set"] = bool(cfg.get(key))
    return out


_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"})


def slugify(text: str, fallback: str = "reel") -> str:
    text = text.translate(_UMLAUTS)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:60].strip("-") or fallback
