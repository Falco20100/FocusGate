"""Watchdog: restart FocusGate if it stops while the commitment lock is on.

This is a visible, logged self-management aid. It is not hidden software and it
does not stop an administrator: a normal quit with the passphrase marks the
state as clean, and the watchdog then exits without a restart.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from .. import paths

log = logging.getLogger(__name__)


def should_restart(config: dict | None, state: dict | None) -> bool:
    """Pure decision: locked + watchdog on + the last exit was not clean."""
    if not isinstance(config, dict) or not isinstance(state, dict):
        return False
    system = config.get("system") or {}
    locked = bool(system.get("lock_enabled") and system.get("lock_hash"))
    watchdog_on = bool(system.get("watchdog_enabled", True))
    clean = bool(state.get("clean_shutdown", True))
    return locked and watchdog_on and not clean


def read_should_restart(data_dir: Path | str | None = None, state_override: dict | None = None) -> bool:
    base = Path(data_dir) if data_dir else paths.app_data_dir()
    try:
        config = json.loads((base / "config.json").read_text(encoding="utf-8"))
    except Exception:
        config = {}
    if state_override is not None:
        state = state_override
    else:
        try:
            state = json.loads((base / "state.json").read_text(encoding="utf-8"))
        except Exception:
            state = {}
    return should_restart(config, state)


def _launch_flags() -> int:
    if os.name == "nt":
        return getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    return 0


def _cmd(*extra: str) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, *extra]
    return [sys.executable, "-m", "focusgate", *extra]


def spawn(parent_pid: int | None = None) -> bool:
    """Start a detached watchdog process for this FocusGate process."""
    pid = int(parent_pid if parent_pid is not None else os.getpid())
    try:
        subprocess.Popen(
            _cmd("--watchdog", str(pid)),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, creationflags=_launch_flags(),
        )
        return True
    except Exception:
        log.exception("Could not start the watchdog")
        return False


def relaunch() -> bool:
    """Start FocusGate again, hidden in the tray."""
    try:
        subprocess.Popen(
            _cmd("--tray"),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, creationflags=_launch_flags(),
        )
        return True
    except Exception:
        log.exception("Watchdog could not restart FocusGate")
        return False


def watchdog_main(parent_pid: int, data_dir: Path | str | None = None) -> int:
    """Wait for the FocusGate process. Restart it once if it stopped while locked."""
    try:
        import psutil
    except Exception:
        return 0
    while True:
        time.sleep(2.0)
        alive = False
        try:
            if psutil.pid_exists(parent_pid):
                proc = psutil.Process(parent_pid)
                alive = proc.status() != psutil.STATUS_ZOMBIE
        except Exception:
            alive = False
        if alive:
            continue
        if read_should_restart(data_dir):
            log.info("Watchdog: FocusGate stopped while locked. Restarting it.")
            relaunch()
        return 0
