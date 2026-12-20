import hashlib
import json
from pathlib import Path
import plistlib
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from macos_update import ASSET, BUNDLE_ID, MacUpdateManager, github_device_code, github_login_environment


class MacUpdateTests(TestCase):
    def test_browser_login_uses_only_the_device_code(self):
        self.assertEqual(github_device_code("! First copy your one-time code: H3L0-ABCD\n"), "H3L0-ABCD")
        self.assertEqual(github_device_code("Authorization failed: H3L0-ABCD\n"), "")
        self.assertEqual(github_device_code("one-time code: H3L0-ABCDE"), "")
        with patch.dict("os.environ", {"GH_TOKEN": "unused", "GH_DEBUG": "api", "GH_FORCE_TTY": "1"}):
            env = github_login_environment()
        self.assertEqual(env["GH_PROMPT_DISABLED"], "1")
        self.assertTrue({"GH_TOKEN", "GH_DEBUG", "GH_FORCE_TTY"}.isdisjoint(env))

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "VERSION").write_text("1.6\n", encoding="utf-8")
        self.manager = MacUpdateManager(self.root)

    def test_check_compares_numeric_versions_and_requires_a_verifiable_asset(self):
        release = {
            "tag_name": "v1.10", "target_commitish": "a" * 40,
            "draft": False, "prerelease": False,
            "assets": [{"name": ASSET, "state": "uploaded", "digest": "sha256:" + "a" * 64}],
        }
        with patch("macos_update._github_cli", return_value="gh"), patch("macos_update._run") as run:
            run.side_effect = lambda *args, **kwargs: SimpleNamespace(stdout=json.dumps(release).encode())
            result = self.manager.check()
            self.assertEqual(result["state"], "available")
            self.assertEqual(result["release_tag"], "v1.10")
            release["assets"][0]["digest"] = None
            self.assertEqual(self.manager.check()["state"], "unavailable")
            release["tag_name"] = "v1.5"
            self.assertEqual(self.manager.check()["state"], "current")

    def test_rejects_a_modified_download_before_extracting_it(self):
        executable = self.root / "Speech to Text.app" / "Contents" / "MacOS" / "Speech to Text"
        result = {
            "target_version": "1.7", "target_revision": "a" * 40,
            "release_tag": "v1.7", "asset_digest": "sha256:" + "a" * 64,
        }
        with patch("macos_update.sys.frozen", True, create=True), patch("macos_update.sys.executable", str(executable)):
            with patch("macos_update._github_cli", return_value="gh"), patch("macos_update._run") as run:
                run.side_effect = lambda *args, **kwargs: Path(args[-1]).write_bytes(b"modified")
                with self.assertRaisesRegex(RuntimeError, "GitHub-Release"):
                    self.manager.prepare_update(result)
                run.assert_called_once()
        self.assertEqual(list(self.root.glob(".speech-to-text-update-*")), [])

    def test_prepares_only_the_expected_bundle_without_touching_the_installed_app(self):
        installed = self.root / "Speech to Text.app"
        executable = installed / "Contents" / "MacOS" / "Speech to Text"
        executable.parent.mkdir(parents=True)
        executable.write_bytes(b"old")
        revision = "a" * 40
        data = b"release archive"
        result = {
            "target_version": "1.7", "target_revision": revision,
            "release_tag": "v1.7", "asset_digest": "sha256:" + hashlib.sha256(data).hexdigest(),
        }

        def fake_command(*args, **kwargs):
            if args[0] == "gh":
                Path(args[-1]).write_bytes(data)
            elif args[0] == "/usr/bin/ditto":
                contents = Path(args[-1]) / "Speech to Text.app" / "Contents"
                resources = contents / "Resources"
                resources.mkdir(parents=True)
                (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": BUNDLE_ID}))
                (resources / "VERSION").write_text("1.7\n", encoding="utf-8")
                (resources / "BUILD_REVISION").write_text(revision, encoding="utf-8")

        with patch("macos_update.sys.frozen", True, create=True), patch("macos_update.sys.executable", str(executable)):
            with patch("macos_update._github_cli", return_value="gh"), patch("macos_update._run", side_effect=fake_command) as run:
                bundle, installer = self.manager.prepare_update(result)
        self.assertEqual(bundle, installed)
        self.assertEqual(run.call_args.args[:2], ("/usr/bin/codesign", "--verify"))
        self.assertTrue(installer.is_file())
        self.assertEqual(executable.read_bytes(), b"old")
