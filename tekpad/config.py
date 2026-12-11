"""Tiny local JSON config (settings, recent files, last session). No network, no telemetry.

The file never goes beside the app: TekPad is often kept in a protected folder (C:\\TekTribe\\Tools), and it
should not write anything there. It lives in %APPDATA%\\TekTribe\\TekPad, next to appearance.json (the look).

Upgrading from TekTribe Text Viewer: when TekPad has no config yet, it reads the old one
(%APPDATA%\\TekTribe\\TextViewer\\config.json) once, so recent files and the last session carry over. The old
file is only read, never changed or deleted.
"""
from __future__ import annotations

import json
import os
import sys


def app_dir() -> str:
    """Folder of the .exe when frozen, else the project folder."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _base() -> str:
    return os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")


def config_path() -> str:
    override = os.environ.get("TEKPAD_CONFIG")
    if override:
        return override
    return os.path.join(_base(), "TekTribe", "TekPad", "config.json")


def config_dir() -> str:
    return os.path.dirname(config_path())


def legacy_config_path() -> str:
    """Where TekTribe Text Viewer 0.1 / 0.2 kept its settings (read once, never written)."""
    override = os.environ.get("TEKPAD_LEGACY_CONFIG")
    if override is not None:
        return override
    return os.path.join(_base(), "TekTribe", "TextViewer", "config.json")


def _read(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load() -> dict:
    path = config_path()
    if os.path.exists(path):
        return _read(path)
    legacy = legacy_config_path()
    return _read(legacy) if legacy else {}


def update(**values) -> None:
    data = load()
    data.update(values)
    path = config_path()
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, path)
