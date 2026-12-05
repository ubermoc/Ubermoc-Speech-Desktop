# Copyright (c) 2026 ubermoc. All rights reserved.
# Proprietary and confidential. See the LICENSE file.
"""Start at login: whether the systemd user unit is enabled. On by default (the installer enables it)."""
import subprocess

UNIT = "ubermoc-speech.service"


def _systemctl(*args):
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=10)


def is_enabled() -> bool:
    try:
        return _systemctl("is-enabled", UNIT).stdout.strip() == "enabled"
    except Exception:  # noqa: BLE001
        return False


def set_enabled(on: bool) -> dict:
    """Enable or disable the unit for the next login. The service that is running now keeps running."""
    try:
        r = _systemctl("enable" if on else "disable", UNIT)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e), "enabled": is_enabled()}
    now = is_enabled()
    return {"ok": now == bool(on), "enabled": now, "error": "" if now == bool(on) else (r.stderr.strip() or "systemctl failed")}
