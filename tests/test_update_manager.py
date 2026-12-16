import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from update_manager import UpdateManager


@unittest.skipUnless(shutil.which("git"), "Git is needed for updater integration tests")
class UpdateManagerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.remote = root / "remote.git"
        self.writer = root / "writer"
        self.installation = root / "app"
        self.git(root, "init", "--bare", "--initial-branch=main", str(self.remote))
        self.git(root, "init", "--initial-branch=main", str(self.writer))
        (self.writer / "VERSION").write_text("1.1\n", encoding="utf-8")
        self.write_commit(self.writer, "Initial version")
        self.git(self.writer, "push", str(self.remote), "main")
        self.git(root, "clone", "--quiet", str(self.remote), str(self.installation))

    def git(self, directory, *arguments):
        return subprocess.run(
            ["git", "-c", "user.name=Updater Test", "-c", "user.email=updater@example.invalid", *arguments],
            cwd=directory, check=True, capture_output=True, text=True, encoding="utf-8",
        ).stdout.strip()

    def write_commit(self, directory, subject):
        (directory / "app.txt").write_text(subject, encoding="utf-8")
        self.git(directory, "add", "app.txt", "VERSION")
        self.git(directory, "commit", "--no-gpg-sign", "-m", subject)
        return self.git(directory, "rev-parse", "HEAD")

    def publish(self, subject, version=None):
        if version:
            (self.writer / "VERSION").write_text(f"{version}\n", encoding="utf-8")
        target = self.write_commit(self.writer, subject)
        self.git(self.writer, "push", str(self.remote), "main")
        return target

    def test_check_compares_fresh_target_even_when_origin_main_is_stale(self):
        manager = UpdateManager(self.installation)
        original = manager.running_revision
        self.git(
            self.installation, "config", "remote.origin.fetch",
            "+refs/heads/unrelated:refs/remotes/origin/unrelated",
        )
        target = self.publish("Fix taskbar icon", "1.12")
        result = manager.check()
        self.assertEqual(result["state"], "available", result)
        self.assertEqual(result["local_revision"], original)
        self.assertEqual(result["target_revision"], target)
        self.assertEqual(result["running_version"], "1.1")
        self.assertEqual(result["target_version"], "1.12")
        self.assertEqual(result["changes"], ["Fix taskbar icon"])
        self.assertEqual(self.git(self.installation, "rev-parse", "origin/main"), original)
        self.assertEqual(self.git(self.installation, "rev-parse", "HEAD"), original)

        self.git(self.installation, "merge", "--ff-only", target)
        result = manager.check()
        self.assertEqual(result["state"], "restart_required", result)
        self.assertEqual(result["running_revision"], original)
        self.assertEqual(result["local_revision"], target)
        self.assertEqual(result["running_version"], "1.1")
        self.assertEqual(result["local_version"], "1.12")
        restarted = UpdateManager(self.installation).check()
        self.assertEqual(restarted["state"], "current")
        self.assertEqual(restarted["running_version"], "1.12")

    def test_distinguishes_unpublished_and_diverged_histories(self):
        manager = UpdateManager(self.installation)
        self.write_commit(self.installation, "Local experiment")
        self.assertEqual(manager.check()["state"], "local_newer")
        self.publish("Different version")
        self.assertEqual(manager.check()["state"], "diverged")

    def test_refuses_wrong_or_detached_branch(self):
        manager = UpdateManager(self.installation)
        self.git(self.installation, "checkout", "-b", "experiment")
        self.assertEqual(manager.check()["state"], "wrong_branch")
        self.git(self.installation, "checkout", "--detach")
        self.assertEqual(manager.check()["state"], "wrong_branch")

    def test_local_changes_and_diagnostics_do_not_reveal_url_credentials(self):
        manager = UpdateManager(self.installation)
        self.git(
            self.installation, "remote", "set-url", "origin",
            "https://my-account:my-password@github.com/example/app.git?token=my-token",
        )
        (self.installation / "uncommitted.txt").write_text("Local notes", encoding="utf-8")
        result = manager.check()
        self.assertEqual(result["state"], "local_changes")
        self.assertEqual(result["source"], "github.com/example/app")
        self.assertNotIn("my-account", result["diagnostics"])
        self.assertNotIn("my-password", result["diagnostics"])
        self.assertNotIn("my-token", result["diagnostics"])

    def test_install_launches_the_previously_checked_commit_without_fetching(self):
        manager = UpdateManager(self.installation)
        target = self.publish("New version")
        checked = manager.check(interactive=True)
        self.assertEqual(checked["state"], "available")
        self.publish("Further unreviewed version")
        with patch("update_manager._run_git") as run_git, patch("update_manager.subprocess.Popen") as popen:
            self.assertTrue(manager.start_update(123, checked))
        run_git.assert_not_called()
        command = popen.call_args.args[0]
        self.assertEqual(command[command.index("--target-revision") + 1], target)
        self.assertEqual(command[command.index("--from-revision") + 1], manager.running_revision)
