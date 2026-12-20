"""Git-basierte Update-Prüfung für die private Windows-Installation."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

from update_runtime import parse_version, read_version


ROOT = Path(__file__).parent.resolve()
REVISION = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


def _run_git(
    root: Path, *arguments: str, interactive: bool = False, timeout: int = 5,
) -> subprocess.CompletedProcess:
    environment = os.environ.copy()
    if not interactive:
        environment["GIT_TERMINAL_PROMPT"] = "0"
        environment["GCM_INTERACTIVE"] = "never"
    # Git-Fehler werden unten anhand stabiler englischer Meldungen eingeordnet.
    environment["LC_ALL"] = "C"
    return subprocess.run(
        ["git", "--no-optional-locks", *arguments], cwd=root, text=True, encoding="utf-8",
        errors="replace", capture_output=True, timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), env=environment,
    )


def _display_source(address: str) -> str:
    """Zeigt bei GitHub den Repository-Namen, ohne Zugangsdaten zu übernehmen."""
    host, path = "", ""
    try:
        parsed = urlsplit(address)
        if parsed.scheme and parsed.netloc:
            host, path = parsed.hostname or "", parsed.path
        else:
            scp = re.fullmatch(r"[^/@\s]+@([^:/\s]+):(.+)", address)
            if scp:
                host, path = scp.groups()
    except ValueError:
        pass
    if host.lower() == "github.com" and re.fullmatch(r"/?[\w.-]+/[\w.-]+", path):
        return "github.com/" + path.lstrip("/").removesuffix(".git")
    return host or "Benutzerdefinierte Quelle"


class UpdateManager:
    def __init__(self, root: Path = ROOT):
        self.root = root.resolve()
        self.running_version = read_version(self.root)
        self.running_revision = ""
        if (self.root / ".git").exists() and shutil.which("git"):
            try:
                revision = _run_git(self.root, "rev-parse", "--verify", "HEAD", timeout=2)
                if revision.returncode == 0:
                    self.running_revision = revision.stdout.strip()
            except (OSError, subprocess.TimeoutExpired):
                pass

    def _settings(self) -> dict:
        try:
            settings = json.loads((self.root / "update_settings.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        if not isinstance(settings, dict):
            raise ValueError("Update-Einstellungen müssen ein JSON-Objekt sein.")
        return settings

    def check(self, interactive: bool = False) -> dict:
        """Vergleicht den Checkout mit dem gerade von der Quelle geladenen Commit."""
        result = {
            "running_revision": self.running_revision,
            "local_revision": "",
            "target_revision": "",
            "running_version": self.running_version,
            "local_version": read_version(self.root),
            "target_version": "",
            "branch": "main",
            "checked_out_branch": "",
            "source": "",
            "changes": [],
        }

        def finish(state: str, message: str) -> dict:
            return {
                **result,
                "state": state,
                "message": message,
                "diagnostics": "\n".join((
                    f"Installation: {self.root}",
                    f"Update-Quelle: {result['source'] or 'unbekannt'}",
                    f"Update-Zweig: {result['branch']}",
                    f"Geöffneter Zweig: {result['checked_out_branch'] or 'unbekannt'}",
                    f"Laufender Stand: {describe_version(result['running_version'], result['running_revision'])}",
                    f"Lokaler Stand: {describe_version(result['local_version'], result['local_revision'])}",
                    f"Verfügbarer Stand: {describe_version(result['target_version'], result['target_revision'])}",
                    f"Status: {message}",
                )),
            }

        if not (self.root / ".git").exists():
            return finish("not_configured", "Diese App wurde außerhalb eines Git-Klons gestartet.")
        if not shutil.which("git"):
            return finish("error", "Git fehlt auf diesem PC. Installiere Git und starte die App neu.")

        try:
            settings = self._settings()
        except (OSError, ValueError):
            return finish("error", "Die lokale Datei update_settings.json konnte nicht gelesen werden.")

        branch = settings.get("branch", "main")
        try:
            if not isinstance(branch, str) or not branch or branch.startswith("-"):
                return finish("source_error", "Der konfigurierte Update-Zweig ist ungültig.")
            if branch != "main" and _run_git(self.root, "check-ref-format", f"refs/heads/{branch}").returncode:
                return finish("source_error", "Der konfigurierte Update-Zweig ist ungültig.")
            result["branch"] = branch
            status = _run_git(self.root, "status", "--porcelain=v2", "--branch")
            if status.returncode:
                return finish("error", "Der lokale Git-Stand konnte nicht gelesen werden.")
            changed = False
            for line in status.stdout.splitlines():
                if line.startswith("# branch.oid "):
                    candidate = line.removeprefix("# branch.oid ")
                    if REVISION.fullmatch(candidate):
                        result["local_revision"] = candidate
                elif line.startswith("# branch.head "):
                    result["checked_out_branch"] = line.removeprefix("# branch.head ")
                elif line and not line.startswith("#"):
                    changed = True

            remote = _run_git(self.root, "remote", "get-url", "origin")
            if remote.returncode == 0:
                result["source"] = _display_source(remote.stdout.strip())
            if not settings.get("enabled", True):
                return finish("disabled", "Die Update-Prüfung ist in den lokalen Einstellungen ausgeschaltet.")
            if remote.returncode:
                return finish("source_error", "Für diese Installation fehlt die Git-Update-Quelle „origin“.")
            if result["checked_out_branch"] != branch:
                return finish(
                    "wrong_branch",
                    f"Updates sind nur im Zweig „{branch}“ möglich. Öffne dafür deine normale App-Installation.",
                )
            if changed:
                return finish(
                    "local_changes",
                    "In diesem App-Ordner sind lokale Änderungen. Sichere sie, bevor du aktualisierst.",
                )
            local = result["local_revision"]
            if not local:
                return finish("error", "Der aktuelle lokale Commit konnte nicht gelesen werden.")

            # Die Prüfung liest den frisch geladenen Stand aus einer eigenen Ref.
            # So hängt das Ergebnis weder von FETCH_HEAD noch von einem Fetch-Refspec ab.
            target_ref = f"refs/stt-updates/{branch}"
            try:
                fetched = _run_git(
                    self.root, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
                    "origin", f"+refs/heads/{branch}:{target_ref}",
                    interactive=interactive, timeout=30,
                )
            except subprocess.TimeoutExpired:
                return finish("network_error", "Die Abfrage der Update-Quelle dauerte zu lange. Prüfe Verbindung und Anmeldung.")
            if fetched.returncode:
                state, message = _fetch_failure(fetched.stderr)
                return finish(state, message)

            resolved = _run_git(self.root, "rev-parse", "--verify", target_ref)
            target = resolved.stdout.strip()
            if resolved.returncode or not REVISION.fullmatch(target):
                return finish("error", "Der frisch geladene Update-Stand konnte nicht gelesen werden.")
            result["target_revision"] = target
            if local == target:
                result["target_version"] = result["local_version"]
                if self.running_revision and self.running_revision != local:
                    return finish("restart_required", "Der neue Stand liegt bereits auf der Festplatte. Starte die App neu.")
                return finish("current", "Auf dem neuesten Stand.")

            version = _run_git(self.root, "show", f"{target}:VERSION")
            if version.returncode == 0:
                result["target_version"] = parse_version(version.stdout)

            distance = _run_git(self.root, "rev-list", "--left-right", "--count", f"{local}...{target}")
            counts = distance.stdout.split()
            if distance.returncode or len(counts) != 2 or not all(count.isdecimal() for count in counts):
                return finish("error", "Lokaler und verfügbarer Stand konnten nicht verglichen werden.")
            if counts[1] == "0":
                return finish("local_newer", "Diese Installation enthält lokale Commits, die noch nicht veröffentlicht sind.")
            if counts[0] != "0":
                return finish(
                    "diverged",
                    "Dieser Ordner und die Update-Quelle enthalten unterschiedliche Commits. Nutze eine saubere App-Installation.",
                )
            changes = _run_git(self.root, "log", "-5", "--format=%s", f"{local}..{target}", "--")
            if changes.returncode == 0:
                result["changes"] = [line[:180] for line in changes.stdout.splitlines() if line.strip()]
            return finish("available", "Neue Version verfügbar.")
        except (OSError, subprocess.TimeoutExpired):
            return finish("error", "Die Update-Prüfung konnte nicht abgeschlossen werden.")

    def start_update(self, process_id: int, result: dict) -> bool:
        local = result.get("local_revision", "")
        target = result.get("target_revision", "")
        branch = result.get("branch", "")
        if result.get("state") != "available" or not branch or not all(
            REVISION.fullmatch(revision) for revision in (local, target)
        ):
            return False
        command = [
            sys.executable, str(self.root / "apply_update.py"), "--root", str(self.root),
            "--pid", str(process_id), "--branch", branch, "--from-revision", local,
            "--target-revision", target,
        ]
        try:
            subprocess.Popen(
                command, cwd=self.root, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0),
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                close_fds=True,
            )
        except OSError:
            return False
        return True


def describe_version(version: str, revision: str) -> str:
    if version and revision:
        return f"{version} ({revision})"
    return version or revision or "unbekannt"


def _fetch_failure(detail: str) -> tuple[str, str]:
    # Den unverarbeiteten Git-Fehler nie anzeigen oder kopieren: Er kann URLs mit Zugangsdaten enthalten.
    detail = detail.lower()
    if any(fragment in detail for fragment in (
        "could not resolve", "failed to connect", "couldn't connect", "network is unreachable",
        "connection timed out", "connection reset", "operation timed out", "proxy", "ssl", "schannel",
    )):
        return "network_error", "Keine Verbindung zur Update-Quelle. Prüfe Internetverbindung und Netzwerkzugang."
    if any(fragment in detail for fragment in (
        "authentication", "could not read username", "could not read password", "terminal prompts disabled",
        "repository not found", "permission denied", "access denied", "error: 401", "error: 403",
    )):
        return (
            "sign_in_required",
            "GitHub-Zugriff fehlt. Suche erneut nach Updates und melde dich mit deinem berechtigten Konto an. "
            "Falls das Problem bleibt, prüfe Einladung und Repository-Adresse.",
        )
    if "couldn't find remote ref" in detail:
        return "source_error", "Der konfigurierte Update-Zweig existiert an der Update-Quelle nicht."
    return "error", "Die Update-Quelle konnte nicht gelesen werden. Prüfe die Quelle und versuche es erneut."

