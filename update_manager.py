"""Sichere Update-Prüfung für die private GitHub-Distribution.

Der Code verwendet ausschliesslich Git. Die GitHub-Anmeldung des jeweiligen
Nutzers bleibt beim Windows Git Credential Manager und nie in der App.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).parent.resolve()
UPDATE_SETTINGS = ROOT / "update_settings.json"


def _run_git(root: Path, *arguments: str, interactive: bool = False) -> subprocess.CompletedProcess:
    """Führt Git für die Update-Funktion aus.

    Die Hintergrundprüfung darf niemals ein Anmeldefenster über die App legen.
    Eine bewusste Prüfung aus den Einstellungen darf dagegen den Windows
    Git Credential Manager einmalig zur Anmeldung öffnen.
    """
    environment = os.environ.copy()
    if not interactive:
        environment["GIT_TERMINAL_PROMPT"] = "0"
        environment["GCM_INTERACTIVE"] = "never"
    return subprocess.run(
        ["git", *arguments], cwd=root, text=True, encoding="utf-8",
        errors="replace", capture_output=True, timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW, env=environment,
    )


class UpdateManager:
    def __init__(self, root: Path = ROOT):
        self.root = root

    def _settings(self) -> dict:
        try:
            return json.loads(UPDATE_SETTINGS.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"branch": "main", "enabled": True}

    def check(self, interactive: bool = False) -> dict:
        """Prüft nur den Remote-Stand und verändert dabei keine Dateien."""
        if not (self.root / ".git").exists():
            return {"state": "not_configured", "message": "Updates werden nach dem ersten privaten GitHub-Setup aktiviert."}
        if not shutil.which("git"):
            return {"state": "error", "message": "Git wurde auf diesem PC nicht gefunden."}
        settings = self._settings()
        if not settings.get("enabled", True):
            return {"state": "disabled", "message": "Automatische Update-Prüfung ist deaktiviert."}
        branch = settings.get("branch", "main")
        try:
            dirty = _run_git(self.root, "status", "--porcelain")
            if dirty.stdout.strip():
                return {"state": "local_changes", "message": "Lokale Code-Änderungen vorhanden – Update wird geschützt nicht überschrieben."}
            fetched = _run_git(self.root, "fetch", "origin", branch, "--quiet", interactive=interactive)
            if fetched.returncode:
                if not interactive:
                    return {
                        "state": "sign_in_required",
                        "message": "Für private Updates bitte einmal auf „Nach Updates suchen“ klicken und dich bei GitHub anmelden.",
                    }
                return {"state": "error", "message": "Update-Server ist gerade nicht erreichbar oder der Zugriff fehlt."}
            local = _run_git(self.root, "rev-parse", "HEAD")
            remote = _run_git(self.root, "rev-parse", f"origin/{branch}")
            if local.returncode or remote.returncode:
                return {"state": "error", "message": "Der Update-Zweig konnte nicht gelesen werden."}
            if local.stdout.strip() == remote.stdout.strip():
                return {"state": "current", "message": "Diese App ist auf dem neuesten Stand."}
            ancestor = _run_git(self.root, "merge-base", "--is-ancestor", "HEAD", f"origin/{branch}")
            if ancestor.returncode == 0:
                return {
                    "state": "available",
                    "message": "Neue Version verfügbar – mit „Jetzt aktualisieren“ wird die App neu gestartet und automatisch aktualisiert.",
                    "branch": branch,
                }
            return {
                "state": "local_newer",
                "message": "Diese Installation enthält eine neuere, noch nicht veröffentlichte Version. Ein Update ist hier nicht nötig.",
            }
        except (OSError, subprocess.TimeoutExpired):
            return {"state": "error", "message": "Update-Prüfung konnte nicht abgeschlossen werden."}

    def start_update(self, process_id: int) -> bool:
        result = self.check(interactive=True)
        if result.get("state") != "available":
            return False
        command = [sys.executable, str(self.root / "apply_update.py"), "--root", str(self.root), "--pid", str(process_id), "--branch", result["branch"]]
        try:
            subprocess.Popen(
                command, cwd=self.root, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
                close_fds=True,
            )
            return True
        except OSError:
            return False
