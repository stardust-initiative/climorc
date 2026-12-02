"""Shared utility functions."""

import platform
import subprocess
from pathlib import Path


def is_wsl() -> bool:
    """Detect if running inside Windows Subsystem for Linux."""
    try:
        return "microsoft" in platform.uname().release.lower()
    except Exception:
        return False


def get_windows_home() -> Path | None:
    """Get the Windows user home directory from WSL (e.g. /mnt/c/Users/name)."""
    try:
        result = subprocess.run(
            ["cmd.exe", "/c", "echo", "%USERPROFILE%"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        win_path = result.stdout.strip()
        if not win_path or "%" in win_path:
            return None
        wsl_result = subprocess.run(
            ["wslpath", "-u", win_path],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return Path(wsl_result.stdout.strip())
    except Exception:
        return None
