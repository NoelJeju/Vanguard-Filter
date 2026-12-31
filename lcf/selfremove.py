"""Full removal: browser policies, the scheduled task, and the installed files.

PIN-gated and triggered from the dashboard, so the person holding the PIN can fully
uninstall this (not just pause filtering) without needing separate Windows admin
credentials. Windows-only for the OS-level steps; on other platforms this just stops
the process, since there's nothing else to tear down (e.g. the dev/start_filter.bat mode).
"""
import os
import subprocess
import sys
import threading
import time

from . import config

TASK_NAME = "LocalContentFilter"


def _reg_cleanup():
    if sys.platform != "win32":
        return
    script = os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts", "private_window_policies.ps1")
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                    "-File", script, "-DataDir", str(config.data_dir()), "-Restore"], check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)


def _task_cleanup():
    if sys.platform != "win32":
        return
    for task in ("VanguardMediaWatchdog", "VanguardFiltering"):
        for action in (["/Change", "/TN", task, "/Disable"], ["/End", "/TN", task], ["/Delete", "/TN", task, "/F"]):
            subprocess.run(["schtasks", *action], capture_output=True)
    for op in ("/End", "/Delete"):
        subprocess.run(["schtasks",op,"/TN","VanguardBrowserCatalogUpdate"] + (["/F"] if op=="/Delete" else []),capture_output=True)
    for action in (["/Change", "/TN", "VanguardOperaSettingsGuard", "/Disable"],
                   ["/End", "/TN", "VanguardOperaSettingsGuard"],
                   ["/Delete", "/TN", "VanguardOperaSettingsGuard", "/F"]):
        subprocess.run(["schtasks"] + action, capture_output=True)
    # Stop recovery first so intentional removal cannot trigger a restart.
    subprocess.run(["schtasks", "/Change", "/TN", "VanguardHealthWatchdog", "/Disable"], capture_output=True)
    subprocess.run(["schtasks", "/End", "/TN", "VanguardHealthWatchdog"], capture_output=True)
    subprocess.run(["schtasks", "/Delete", "/TN", "VanguardHealthWatchdog", "/F"], capture_output=True)
    subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], capture_output=True)


def _self_delete_files():
    if sys.platform != "win32":
        return
    from pathlib import Path
    import secrets
    ticket = secrets.token_hex(16)
    (config.data_dir() / "removal.pending").write_text(ticket, encoding="ascii")
    script = Path(__file__).resolve().parents[1] / "scripts" / "queue_removal.ps1"
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                    "-File", str(script), "-Ticket", ticket, "-ServicePid", str(os.getpid())],
                   check=True, creationflags=subprocess.CREATE_NO_WINDOW)


def run(delay_seconds: float = 1.5) -> None:
    """Tear everything down on a background thread, after the HTTP response announcing
    this has already gone out (the process exits partway through, so it can't reply after)."""
    def _go():
        time.sleep(delay_seconds)
        _reg_cleanup()
        _task_cleanup()
        _self_delete_files()
        os._exit(0)

    threading.Thread(target=_go, daemon=True).start()
