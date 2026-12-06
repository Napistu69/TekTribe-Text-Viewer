"""Tiny local JSON config (settings, recent files, last session). No network, no telemetry.

Unlike the audio converter, the file never goes beside the app: this tool is often kept in a protected
folder (C:\\TekTribe\\Tools), and a viewer should not write anything there. It lives in %APPDATA%.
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


def config_path() -> str:
    override = os.environ.get("TEKTRIBE_TEXT_VIEWER_CONFIG")
    if override:
        return override
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "TekTribe", "TextViewer", "config.json")


def load() -> dict:
    try:
        with open(config_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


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
