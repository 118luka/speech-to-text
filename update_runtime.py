"""Lokale Versions- und Startinformationen für App und Updater."""

import json
try:
    import msvcrt
except ImportError:
    msvcrt = None
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parent
UPDATE_DIR = ROOT / ".stt-update"


def parse_version(text: str) -> str:
    value = text.strip()
    return value if re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", value) else ""


def read_version(root: Path = ROOT) -> str:
    try:
        return parse_version((root / "VERSION").read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return ""


def use_update_dependencies():
    try:
        manifest = json.loads((UPDATE_DIR / "dependencies.json").read_text(encoding="utf-8"))
        name = manifest["path"]
        if not isinstance(name, str) or not re.fullmatch(r"packages-[a-f0-9]{32}", name):
            return
        location = (UPDATE_DIR / name).resolve()
        if location.parent == UPDATE_DIR.resolve() and location.is_dir():
            sys.path.insert(1, str(location))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        pass


def update_in_progress():
    if msvcrt is None:
        return False
    try:
        with (UPDATE_DIR / "lock").open("r+b") as lock:
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                return True
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    return False


def read_install_result():
    try:
        result = json.loads((UPDATE_DIR / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if (isinstance(result, dict) and result.get("state") in ("success", "failed")
            and isinstance(result.get("message"), str)):
        return result
    return {}

