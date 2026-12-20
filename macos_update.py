"""Install verified macOS bundles from this project's GitHub releases."""

import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile

from update_runtime import parse_version, read_version


REPOSITORY = "118luka/speech-to-text"
RELEASES_URL = f"https://github.com/{REPOSITORY}/releases/latest"
GITHUB_DEVICE_URL = "https://github.com/login/device"
ASSET = "Speech-to-Text-macOS.zip"
BUNDLE_ID = "com.speechtotext.desktop"

INSTALL_SCRIPT = """#!/bin/sh
set -eu
pid=$1
app=$2
stage=$3
new="$stage/unpacked/Speech to Text.app"
backup="$stage/previous.app"
for i in $(seq 1 30); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
done
if kill -0 "$pid" 2>/dev/null; then
    exit 1
fi
/bin/mv "$app" "$backup"
if /bin/mv "$new" "$app"; then
    if /usr/bin/open "$app"; then
        # Keep the old bundle through launch. Only our private staging directory is removed.
        /bin/rm -rf "$stage"
        exit 0
    fi
    /bin/mv "$app" "$new"
fi
/bin/mv "$backup" "$app"
/usr/bin/open "$app"
exit 1
"""


def _github_cli():
    bundled = Path(__file__).parent / "tools" / "gh"
    if bundled.is_file() and os.access(bundled, os.X_OK):
        return str(bundled)
    return shutil.which("gh", path=os.pathsep.join((
        os.environ.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin",
    )))


def github_login_command():
    cli = _github_cli()
    if not cli:
        return ()
    return (cli, "auth", "login", "--hostname", "github.com", "--web", "--skip-ssh-key", "--clipboard=false")


def github_login_environment():
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1", "NO_COLOR": "1"}
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "GH_DEBUG", "GH_FORCE_TTY"):
        env.pop(name, None)
    return env


def github_device_code(output):
    match = re.search(r"one-time code:\s*([A-Z0-9]{4}-[A-Z0-9]{4})(?![A-Z0-9-])", output)
    return match.group(1) if match else ""


def _run(*command, timeout):
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"}
    return subprocess.run(command, env=env, capture_output=True, check=True, timeout=timeout)


def _version_key(version):
    return tuple(map(int, version.split(".")))


class MacUpdateManager:
    def __init__(self, root):
        self.running_version = read_version(root)
        try:
            revision = (root / "BUILD_REVISION").read_text(encoding="utf-8").strip()
        except OSError:
            revision = ""
        self.running_revision = revision if re.fullmatch(r"[a-f0-9]{40}", revision) else ""

    def check(self, interactive=False):
        cli = _github_cli()
        if not cli:
            return self._unavailable("Für automatische Updates bitte die App von GitHub-Downloads installieren.")
        if not self.running_version:
            return self._unavailable("Die installierte Version konnte nicht ermittelt werden.")
        try:
            release = json.loads(_run(
                cli, "api", "--hostname", "github.com", f"repos/{REPOSITORY}/releases/latest", timeout=15,
            ).stdout)
            version = parse_version(release["tag_name"].removeprefix("v"))
            if not version or release["tag_name"] != "v" + version or release["draft"] or release["prerelease"]:
                raise ValueError("Invalid release metadata")
            if _version_key(version) <= _version_key(self.running_version):
                return {"state": "current", "message": "Speech to Text ist aktuell.", "release_url": RELEASES_URL}
            asset = next(item for item in release["assets"] if item["name"] == ASSET and item["state"] == "uploaded")
            digest = asset.get("digest") or ""
            if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
                raise ValueError("Release asset is missing its digest")
        except subprocess.CalledProcessError:
            return {
                "state": "sign_in", "message": "Melde dich bei GitHub mit einem Konto mit Projektzugriff an.",
                "release_url": RELEASES_URL,
            }
        except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError, AttributeError, StopIteration):
            return self._unavailable("Es konnte kein überprüfbares macOS-Update gefunden werden.")
        return {
            "state": "available", "message": "Neue Version verfügbar.",
            "target_version": version, "target_revision": release.get("target_commitish") or "v" + version,
            "release_tag": "v" + version,
            "asset_digest": digest, "release_url": RELEASES_URL,
        }

    @staticmethod
    def _unavailable(message):
        return {"state": "unavailable", "message": message, "release_url": RELEASES_URL}

    def prepare_update(self, result):
        executable = Path(sys.executable)
        bundle = executable.parents[2]
        if (not getattr(sys, "frozen", False) or bundle.suffix != ".app"
                or executable.parent != bundle / "Contents" / "MacOS"):
            raise RuntimeError("Öffne die installierte Speech to Text.app aus dem Ordner Programme.")
        if not os.access(bundle.parent, os.W_OK):
            raise RuntimeError("Der App-Ordner ist nicht beschreibbar. Lade das Update über GitHub herunter.")
        cli = _github_cli()
        if not cli:
            raise RuntimeError("GitHub CLI wurde nicht gefunden.")

        stage = Path(tempfile.mkdtemp(prefix=".speech-to-text-update-", dir=bundle.parent))
        try:
            archive = stage / ASSET
            _run(cli, "release", "download", result["release_tag"], "--repo", f"github.com/{REPOSITORY}",
                 "--pattern", ASSET, "--output", str(archive), timeout=600)
            with archive.open("rb") as file:
                digest = "sha256:" + hashlib.file_digest(file, "sha256").hexdigest()
            if digest != result["asset_digest"]:
                raise RuntimeError("Die heruntergeladene Datei stimmt nicht mit dem GitHub-Release überein.")
            destination = stage / "unpacked"
            _run("/usr/bin/ditto", "-x", "-k", str(archive), str(destination), timeout=120)
            new = destination / "Speech to Text.app"
            with (new / "Contents" / "Info.plist").open("rb") as file:
                info = plistlib.load(file)
            resources = new / "Contents" / "Resources"
            if (new.is_symlink() or info.get("CFBundleIdentifier") != BUNDLE_ID
                    or read_version(resources) != result["target_version"]):
                raise RuntimeError("Das Paket enthält nicht die erwartete App-Version.")
            revision = result["target_revision"]
            if re.fullmatch(r"[a-f0-9]{40}", revision) and (
                    (resources / "BUILD_REVISION").read_text(encoding="utf-8").strip() != revision):
                raise RuntimeError("Das Paket wurde aus einem anderen Commit gebaut.")
            _run("/usr/bin/codesign", "--verify", "--deep", "--strict", str(new), timeout=60)
            archive.unlink()
            installer = stage / "install.sh"
            installer.write_text(INSTALL_SCRIPT, encoding="utf-8")
            return bundle, installer
        except Exception:
            shutil.rmtree(stage, ignore_errors=True)
            raise

    @staticmethod
    def start_update(pid, prepared):
        bundle, installer = prepared
        subprocess.Popen(
            ["/bin/sh", str(installer), str(pid), str(bundle), str(installer.parent)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
