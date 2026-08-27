"""Wird ausserhalb der App gestartet, aktualisiert den Code und startet sie neu."""

from __future__ import annotations

import argparse
import ctypes
from pathlib import Path
import subprocess
import sys
import time


def process_is_running(process_id: int) -> bool:
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, process_id)
    if not handle:
        return False
    exit_code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return exit_code.value == 259


def log(root: Path, message: str):
    with (root / "stt-update.log").open("a", encoding="utf-8") as file:
        file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} | {message}\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--branch", default="main")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    for _ in range(100):
        if not process_is_running(args.pid):
            break
        time.sleep(.1)
    try:
        old_revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True, encoding="utf-8",
            errors="replace", capture_output=True, timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout.strip()
        updated = subprocess.run(
            ["git", "pull", "--ff-only", "origin", args.branch], cwd=root, text=True,
            encoding="utf-8", errors="replace", capture_output=True, timeout=90,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if updated.returncode:
            log(root, f"Update fehlgeschlagen: {updated.stderr.strip()}")
            return 1
        changed = subprocess.run(
            ["git", "diff", "--name-only", old_revision, "HEAD"], cwd=root, text=True,
            encoding="utf-8", errors="replace", capture_output=True, timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if "requirements-desktop.txt" in changed.stdout.splitlines():
            packages = subprocess.run(
                [sys.executable, "-m", "pip", "install", "-r", "requirements-desktop.txt"], cwd=root,
                text=True, encoding="utf-8", errors="replace", capture_output=True, timeout=300,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if packages.returncode:
                log(root, f"Neue Abhängigkeiten konnten nicht installiert werden: {packages.stderr.strip()}")
                return 1
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        executable = str(pythonw if pythonw.exists() else sys.executable)
        subprocess.Popen([executable, "stt_qt.py"], cwd=root, creationflags=subprocess.CREATE_NO_WINDOW)
        log(root, "Update erfolgreich installiert.")
        return 0
    except Exception as error:
        log(root, f"Updatefehler: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
