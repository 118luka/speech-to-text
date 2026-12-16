import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import apply_update as updater


class ApplyUpdateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workspace = tempfile.TemporaryDirectory()
        cls.addClassCleanup(workspace.cleanup)
        cls.fixture = Path(workspace.name).resolve()

        def git(*args):
            return cls.run_git(cls.fixture, *args)

        git("init", "--initial-branch=main")
        (cls.fixture / ".gitignore").write_text("/.stt-update/\n/stt-update.log\n/settings.json\n", encoding="utf-8")
        app = cls.fixture / "stt_qt.py"
        app.write_text("version = 'old'\n", encoding="utf-8")
        (cls.fixture / "VERSION").write_text("1.12\n", encoding="utf-8")
        git("add", ".")
        git("commit", "-m", "Original version")
        cls.old = git("rev-parse", "HEAD")
        git("switch", "-c", "candidate")
        app.write_text("version = 'new'\n", encoding="utf-8")
        (cls.fixture / "VERSION").write_text("2.0\n", encoding="utf-8")
        git("commit", "-am", "New version")
        cls.target = git("rev-parse", "HEAD")
        git("switch", "main")

    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve() / "repo"
        shutil.copytree(self.fixture, self.root)
        self.app = self.root / "stt_qt.py"
        self.state = self.root / updater.STATE_DIR
        self.state.mkdir()

    @staticmethod
    def run_git(root, *args):
        return subprocess.run(
            ["git", "-c", "user.email=updater@example.invalid", "-c", "user.name=Updater Tests",
             "-c", "commit.gpgsign=false", *args], cwd=root, capture_output=True,
            text=True, check=True, timeout=15,
        ).stdout.strip()

    def git(self, *args):
        return self.run_git(self.root, *args)

    def install(self):
        return updater.install(self.root, self.state, "main", self.old, self.target)

    def result(self):
        return json.loads((self.state / "result.json").read_text(encoding="utf-8"))

    def test_installs_exact_commit_and_reports_matching_ready_transaction(self):
        def candidate(root, ready):
            self.assertEqual(root, self.root)
            self.assertEqual(self.git("rev-parse", "HEAD"), self.target)
            self.assertEqual(self.git("branch", "--show-current"), "main")
            ready.touch()
            return SimpleNamespace(poll=lambda: None)

        with patch.object(updater, "launch", side_effect=candidate) as launch:
            self.assertEqual(self.install(), 0)
        launch.assert_called_once()
        self.assertEqual(self.result()["state"], "success")
        self.assertEqual(self.result()["message"], "Update auf 2.0 installiert.")
        self.assertEqual(self.result()["transaction"], launch.call_args.args[1].name)

    def test_failed_start_restores_code_and_packages_and_relaunches_previous_version(self):
        manifest = self.state / updater.DEPENDENCIES
        previous = self.state / ("packages-" + "0" * 32)
        previous.mkdir()
        manifest.write_text(json.dumps({"path": previous.name}), encoding="utf-8")
        staged = self.state / ("packages-" + "1" * 32)
        staged.mkdir()

        def candidate(root, ready=None):
            if ready is not None:
                self.assertEqual(json.loads(manifest.read_text(encoding="utf-8"))["path"], staged.name)
                return SimpleNamespace(poll=lambda: 1)
            self.assertEqual(self.git("rev-parse", "HEAD"), self.old)
            self.assertEqual(json.loads(manifest.read_text(encoding="utf-8"))["path"], previous.name)
            return SimpleNamespace()

        with patch.object(updater, "launch", side_effect=candidate) as launch:
            with patch.object(updater, "stage_packages", return_value=staged):
                self.assertEqual(self.install(), 1)
        self.assertEqual(launch.call_count, 2)
        self.assertTrue(previous.is_dir())
        self.assertFalse(staged.exists())
        self.assertIn("'old'", self.app.read_text(encoding="utf-8"))
        self.assertEqual(self.result()["state"], "failed")

    def test_does_not_overwrite_new_worktree_changes_after_the_check(self):
        self.app.write_text("version = 'local edit'\n", encoding="utf-8")
        with patch.object(updater, "launch") as launch:
            self.assertEqual(self.install(), 1)
        launch.assert_called_once_with(self.root)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.old)
        self.assertIn("'local edit'", self.app.read_text(encoding="utf-8"))
        self.assertEqual(self.result()["state"], "failed")

    def test_preserves_ignored_personal_file_when_target_contains_same_path(self):
        self.git("switch", "candidate")
        settings = self.root / "settings.json"
        settings.write_text("public tracked file", encoding="utf-8")
        self.git("add", "--force", "settings.json")
        self.git("commit", "-m", "Add colliding tracked file")
        self.target = self.git("rev-parse", "HEAD")
        self.git("switch", "main")
        settings.write_text("personal settings", encoding="utf-8")
        with patch.object(updater, "launch") as launch:
            self.assertEqual(self.install(), 1)
        launch.assert_called_once_with(self.root)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.old)
        self.assertEqual(settings.read_text(encoding="utf-8"), "personal settings")


if __name__ == "__main__":
    unittest.main()
