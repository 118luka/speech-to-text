"""Installiert einen geprüften Git-Stand und stellt ihn bei Startfehlern wieder her."""

from __future__ import annotations

import argparse
from contextlib import suppress
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

from update_runtime import read_version


STATE_DIR = ".stt-update"
DEPENDENCIES = "dependencies.json"
REQUIREMENTS = "requirements-desktop.txt"
READY_TIMEOUT = 30
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class UpdateError(RuntimeError):
    """Ein Updatefehler, dessen Text in der App angezeigt werden darf."""


def wait_for_exit(process_id: int) -> bool:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.OpenProcess(0x00100000, False, process_id)  # SYNCHRONIZE
    if not handle:
        if ctypes.get_last_error() == 87:  # ERROR_INVALID_PARAMETER: PID existiert nicht mehr.
            return True
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        status = kernel.WaitForSingleObject(handle, 20_000)
        if status == 0xFFFFFFFF:  # WAIT_FAILED
            raise ctypes.WinError(ctypes.get_last_error())
        return status == 0  # WAIT_OBJECT_0
    finally:
        kernel.CloseHandle(handle)


def git(root: Path, *args: str, accepted=(0,), timeout=25) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    result = subprocess.run(
        ["git", *args], cwd=root, env=env, capture_output=True,
        encoding="utf-8", errors="replace", timeout=timeout, creationflags=NO_WINDOW,
    )
    if result.returncode not in accepted:
        raise UpdateError(f"Git konnte „{args[0]}“ nicht ausführen (Code {result.returncode}).")
    return result


def current_checkout(root: Path) -> tuple[str, str]:
    branch = git(root, "symbolic-ref", "--quiet", "--short", "HEAD", accepted=(0, 1)).stdout.strip()
    revision = git(root, "rev-parse", "--verify", "HEAD").stdout.strip()
    return branch, revision


def verify_revision(root: Path, branch: str, revision: str) -> None:
    if current_checkout(root) != (branch, revision):
        raise UpdateError("Der Git-Zweig oder Versionsstand hat sich seit der Prüfung geändert.")


def verify_checkout(root: Path, branch: str, revision: str) -> None:
    verify_revision(root, branch, revision)
    if git(root, "status", "--porcelain").stdout.strip():
        raise UpdateError("Seit der Prüfung sind lokale Dateien im Git-Ordner hinzugekommen oder geändert worden.")


def atomic_write(path: Path, content: bytes) -> None:
    temp = path.with_name(f".{path.name}-{uuid.uuid4().hex}")
    try:
        temp.write_bytes(content)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def note(root: Path, message: str) -> None:
    with suppress(OSError):
        with (root / "stt-update.log").open("a", encoding="utf-8") as file:
            file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} | {message}\n")


def report(root: Path, state: Path, status: str, message: str, **fields: str) -> None:
    data = {"state": status, "message": message, **fields}
    atomic_write(state / "result.json", json.dumps(data, ensure_ascii=False).encode("utf-8"))
    note(root, message)


def packages_path(state: Path, name: str) -> Path | None:
    if not re.fullmatch(r"packages-[a-f0-9]{32}", name):
        return None
    path = state / name
    if path.is_symlink() or path.resolve() != state.resolve() / name:
        return None
    return path


def discard_packages(state: Path, name: str) -> None:
    with suppress(OSError):
        path = packages_path(state, name)
        if path is not None and path.is_dir():
            shutil.rmtree(path, ignore_errors=True)


def stage_packages(root: Path, state: Path, old: str, target: str) -> Path | None:
    changed = git(root, "diff", "--quiet", old, target, "--", REQUIREMENTS, accepted=(0, 1))
    if changed.returncode == 0:
        return None
    requirements = git(root, "show", f"{target}:{REQUIREMENTS}").stdout
    packages = state / f"packages-{uuid.uuid4().hex}"
    python = Path(sys.executable)
    console_python = python.with_name("python.exe")
    if console_python.is_file():
        python = console_python
    try:
        with tempfile.TemporaryDirectory(dir=state) as temp:
            snapshot = Path(temp) / REQUIREMENTS
            snapshot.write_text(requirements, encoding="utf-8")
            result = subprocess.run(
                [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
                 "--ignore-installed", "--target", str(packages), "-r", str(snapshot)],
                cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=600, creationflags=NO_WINDOW,
            )
        if result.returncode or not packages.is_dir():
            raise UpdateError(f"Die neuen Python-Pakete konnten nicht vorbereitet werden (Code {result.returncode}).")
        return packages
    except Exception:
        discard_packages(state, packages.name)
        raise


def launch(root: Path, ready: Path | None = None) -> subprocess.Popen:
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    if pythonw.is_file():
        python = pythonw
    env = os.environ.copy()
    env.pop("STT_UPDATE_READY_FILE", None)
    env["STT_UPDATE_OWNED_LAUNCH"] = "1"
    if ready is not None:
        env["STT_UPDATE_READY_FILE"] = str(ready)
    return subprocess.Popen(
        [str(python), str(root / "stt_qt.py")],
        cwd=root, env=env, creationflags=NO_WINDOW,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def wait_until_ready(child: subprocess.Popen, ready: Path) -> None:
    deadline = time.monotonic() + READY_TIMEOUT
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise UpdateError("Die neue Version wurde beim Start beendet.")
        if ready.is_file() and child.poll() is None:
            return
        time.sleep(0.1)
    raise UpdateError("Die neue Version hat den Start nicht bestätigt.")


def stop_candidate(child: subprocess.Popen) -> None:
    if child.poll() is None:
        child.terminate()
        child.wait(timeout=5)


def restore_checkout(root: Path, branch: str, old: str, target: str) -> None:
    if current_checkout(root) == (branch, old):
        return
    verify_checkout(root, branch, target)
    # Git schützt normale lokale Änderungen mit --keep. Schütze zusätzlich
    # ignorierte Dateien, die beim Rückwechsel wieder zu Projektdateien würden.
    restored = git(root, "diff", "--no-renames", "--diff-filter=A", "--name-only", "-z", target, old)
    for relative in filter(None, restored.stdout.split("\0")):
        path = root / relative
        ancestors = path.relative_to(root).parents
        if path.exists() or path.is_symlink() or any(
            (root / parent).is_symlink() or (root / parent).is_file()
            for parent in ancestors if parent != Path(".")
        ):
            raise UpdateError("Eine neue lokale Datei blockiert die sichere Wiederherstellung.")
    git(root, "reset", "--keep", old)
    verify_checkout(root, branch, old)


def error_message(error: Exception) -> str:
    if isinstance(error, UpdateError):
        return str(error)
    if isinstance(error, subprocess.TimeoutExpired):
        return "Ein Schritt der Installation hat zu lange gedauert."
    return f"Die Installation konnte nicht abgeschlossen werden ({type(error).__name__})."


def install(root: Path, state: Path, branch: str, old: str, target: str) -> int:
    note(root, f"Update von {old[:7]} auf {target[:7]} begonnen.")
    dependency_file = state / DEPENDENCIES
    ready = state / f"ready-{uuid.uuid4().hex}"
    prior_dependencies = None
    manifest_written = False
    changed_checkout = False
    packages = None
    child = None
    try:
        verify_checkout(root, branch, old)
        if git(root, "merge-base", "--is-ancestor", old, target, accepted=(0, 1)).returncode != 0:
            raise UpdateError("Der geprüfte Stand lässt sich nicht ohne Zusammenführen installieren.")
        if dependency_file.exists():
            prior_dependencies = dependency_file.read_bytes()
        packages = stage_packages(root, state, old, target)
        verify_checkout(root, branch, old)
        changed_checkout = True
        git(root, "merge", "--ff-only", "--no-overwrite-ignore", target, timeout=90)
        verify_checkout(root, branch, target)
        if packages is not None:
            atomic_write(dependency_file, json.dumps({"path": packages.name}).encode("utf-8"))
            manifest_written = True
        child = launch(root, ready)
        wait_until_ready(child, ready)
        version = read_version(root) or f"Commit {target[:7]}"
        report(root, state, "success", f"Update auf {version} installiert.", transaction=ready.name)
    except Exception as error:
        message = error_message(error)
        try:
            if child is not None:
                stop_candidate(child)
            if changed_checkout:
                restore_checkout(root, branch, old, target)
            else:
                verify_revision(root, branch, old)
            if manifest_written:
                if prior_dependencies is None:
                    dependency_file.unlink(missing_ok=True)
                else:
                    atomic_write(dependency_file, prior_dependencies)
                manifest_written = False
        except Exception as recovery_error:
            failure = f"{message} Wiederherstellung abgebrochen: {error_message(recovery_error)}"
            note(root, failure)
            with suppress(OSError):
                report(root, state, "failed", failure)
            return 1
        with suppress(OSError):
            report(root, state, "failed", f"{message} Die bisherige Version wurde beibehalten.")
        try:
            launch(root)
        except OSError:
            failure = f"{message} Bitte öffne die bisherige Version über deine Verknüpfung."
            note(root, failure)
            with suppress(OSError):
                report(root, state, "failed", failure)
        return 1
    else:
        if packages is not None and prior_dependencies:
            with suppress(ValueError, TypeError, KeyError, OSError):
                discard_packages(state, json.loads(prior_dependencies)["path"])
        return 0
    finally:
        with suppress(OSError):
            ready.unlink(missing_ok=True)
        if packages is not None and not manifest_written:
            discard_packages(state, packages.name)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--from-revision", required=True)
    parser.add_argument("--target-revision", required=True)
    args = parser.parse_args()
    for revision in (args.from_revision, args.target_revision):
        if not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", revision):
            parser.error("Git revisions must be full commit IDs.")
    if args.pid <= 0 or args.pid == os.getpid():
        parser.error("The original app process ID is invalid.")

    import msvcrt

    root = args.root.resolve()
    state = root / STATE_DIR
    try:
        if state.resolve() != state:
            raise UpdateError("Der Update-Ordner verweist auf einen anderen Speicherort.")
        state.mkdir(exist_ok=True)
        with (state / "lock").open("a+b") as lock:
            try:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                note(root, "Es läuft bereits eine Update-Installation.")
                return 1
            if not wait_for_exit(args.pid):
                report(root, state, "failed", "Die laufende App hat sich nicht beendet. Bitte versuche es erneut.")
                return 1
            return install(root, state, args.branch, args.from_revision, args.target_revision)
    except (OSError, UpdateError) as error:
        failure = error_message(error)
        note(root, failure)
        with suppress(OSError):
            if state.resolve() == state:
                report(root, state, "failed", failure)
        try:
            if wait_for_exit(args.pid):
                verify_revision(root, args.branch, args.from_revision)
                launch(root)
        except (OSError, subprocess.SubprocessError, UpdateError):
            note(root, "Die bisherige Version konnte nicht erneut gestartet werden.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
