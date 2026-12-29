"""Load and save config.json, history.jsonl and state.json."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .. import paths
from .models import AppConfig


def load_config(path: Path | None = None) -> AppConfig:
    """Load the config. Returns defaults when the file is missing or invalid."""
    target = path or paths.config_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        return AppConfig.model_validate(raw)
    except FileNotFoundError:
        return AppConfig()
    except (json.JSONDecodeError, ValidationError, OSError):
        return AppConfig()


def save_config(config: AppConfig, path: Path | None = None) -> None:
    """Write the config atomically."""
    target = path or paths.config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    data = config.model_dump_json(indent=2)
    fd, tmp = tempfile.mkstemp(prefix="config-", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def export_config(config: AppConfig) -> dict[str, Any]:
    """Settings for export. Never contains API keys."""
    return config.model_dump()


def import_config(data: dict[str, Any]) -> AppConfig:
    """Validate imported settings. Raises ValueError on bad input."""
    try:
        return AppConfig.model_validate(data)
    except ValidationError as exc:
        raise ValueError(str(exc)) from exc
