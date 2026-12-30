"""Apply a downloaded FocusGate installer after FocusGate exits, then start FocusGate again."""

from __future__ import annotations

import base64
import subprocess
from pathlib import Path


def _quote_ps(text: str) -> str:
    return str(text).replace("'", "''")


def build_helper_script(installer: Path, app_exe: Path, pid: int) -> str:
    """PowerShell that waits for this process to exit, installs silently and restarts the app."""
    return (
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        f"Wait-Process -Id {int(pid)} -Timeout 90\n"
        f"Start-Process -FilePath '{_quote_ps(installer)}' "
        "-ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART' -Wait\n"
        f"Remove-Item -LiteralPath '{_quote_ps(installer)}' -Force\n"
        f"Start-Process -FilePath '{_quote_ps(app_exe)}'\n"
    )


def launch_installer_and_restart(installer: Path, app_exe: Path, pid: int) -> None:
    """Start a hidden helper that outlives FocusGate: wait for it to exit, install, restart."""
    script = build_helper_script(installer, app_exe, pid)
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    # CREATE_NO_WINDOW works; DETACHED_PROCESS makes PowerShell exit at once.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(
        [
            "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-WindowStyle", "Hidden", "-EncodedCommand", encoded,
        ],
        creationflags=flags,
        close_fds=True,
    )
