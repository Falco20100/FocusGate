"""Local data locations. Everything lives under %APPDATA%\\FocusGate."""

from __future__ import annotations

import os
from pathlib import Path

from . import APP_NAME


def app_data_dir() -> Path:
    """Return the per-user data folder and create it if needed.

    FOCUSGATE_DATA_DIR overrides the location (used by tests and dev).
    """
    override = os.environ.get("FOCUSGATE_DATA_DIR")
    if override:
        base = Path(override)
    else:
        appdata = os.environ.get("APPDATA")
        root = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        base = root / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def config_path() -> Path:
    return app_data_dir() / "config.json"


def secrets_path() -> Path:
    return app_data_dir() / "secrets.dat"


def state_path() -> Path:
    return app_data_dir() / "state.json"


def history_path() -> Path:
    return app_data_dir() / "history.jsonl"


def db_path() -> Path:
    return app_data_dir() / "focusgate.db"


def proofs_dir() -> Path:
    path = app_data_dir() / "proofs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def runtime_dir() -> Path:
    path = app_data_dir() / "runtime"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = app_data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path
