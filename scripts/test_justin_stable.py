import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("stable", Path(__file__).with_name("justin-stable.py"))
stable = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stable)


def init_test_repo(directory):
    def run(*args):
        return subprocess.check_output(["git", *args], cwd=directory, text=True).strip()

    run("init", "-b", "upstream")
    run("config", "user.name", "Test")
    run("config", "user.email", "test@example.com")
    return run


class StableTests(unittest.TestCase):
    def test_only_published_stable_releases_ordered_numerically(self):
        releases = [
            {"tag_name": tag, "draft": draft, "prerelease": prerelease}
            for tag, draft, prerelease in [
                ("v1.9.0", False, False),
                ("v1.10.0", False, False),
                ("v2.0.0", True, False),
                ("v3.0.0", False, True),
                ("v4.0.0-rc1", False, False),
                ("justin-abcdef", False, False),
            ]
        ]
        self.assertEqual(stable.select_release(releases), "v1.10.0")
        with self.assertRaises(ValueError):
            stable.select_release(releases[2:])

    def test_pagination_does_not_hide_a_newer_stable_release(self):
        def release(tag):
            return {"tag_name": tag, "draft": False, "prerelease": False}

        from io import BytesIO
        with patch.object(stable, "urlopen", side_effect=[
            BytesIO(json.dumps([release("v1.0.0")] * 100).encode()),
            BytesIO(json.dumps([release("v2.0.0")]).encode()),
        ]):
            self.assertEqual(stable.latest_stable(), "v2.0.0")

    def test_rollback_and_moved_tags_stop_before_merge(self):
        record = {"tag": "v2.0.0", "commit": "a" * 40}
        with patch.object(stable, "git") as git:
            for tag, commit in [("v1.0.0", "b" * 40), ("v2.0.0", "b" * 40)]:
                with self.assertRaises(ValueError):
                    stable.integrate(record, tag, commit)
            git.assert_not_called()

    def test_merge_conflict_leaves_the_record_unchanged(self):
        record = {"tag": "v1.0.0", "commit": "a" * 40}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "stable.json"
            original = json.dumps(record)
            path.write_text(original)
            with patch.object(stable, "RECORD", path), patch.object(stable, "git", side_effect=[
                "", subprocess.CalledProcessError(1, ["git", "merge"]), "core/conflict.go",
            ]):
                with self.assertRaises(subprocess.CalledProcessError):
                    stable.integrate(record, "v2.0.0", "b" * 40)
            self.assertEqual(path.read_text(), original)

    def test_workflow_only_conflicts_keep_fork_ci_and_discard_upstream_github_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = init_test_repo(root)

            (root / ".github" / "workflows").mkdir(parents=True)
            (root / ".github" / "workflows" / "release.yml").write_text("name: upstream v1\n")
            (root / "app.txt").write_text("v1\n")
            run("add", ".")
            run("commit", "-m", "upstream v1.0.0")
            v1 = run("rev-parse", "HEAD")

            # Fork removes upstream workflows and adds its own workflow + record.
            run("checkout", "-b", "justin-stable")
            run("rm", ".github/workflows/release.yml")
            (root / ".github" / "justin").mkdir(parents=True, exist_ok=True)
            (root / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
            record_path = Path(".github/justin/upstream-stable.json")
            record = {"tag": "v1.0.0", "commit": v1}
            (root / record_path).write_text(json.dumps(record, indent=2) + "\n")
            (root / ".github" / "workflows" / "justin-bundle.yml").write_text("name: fork\n")
            run("add", ".")
            run("commit", "-m", "fork setup")

            # Upstream v2.0.0 modifies the deleted workflow (modify/delete conflict) and adds a new one.
            run("checkout", "upstream")
            (root / ".github" / "workflows" / "release.yml").write_text("name: upstream v2\n")
            (root / ".github" / "workflows" / "new-upstream.yml").write_text("name: new\n")
            (root / "app.txt").write_text("v2\n")
            run("add", ".")
            run("commit", "-m", "upstream v2.0.0")
            v2 = run("rev-parse", "HEAD")

            run("checkout", "justin-stable")
            old_cwd = os.getcwd()
            try:
                os.chdir(root)
                stable.integrate(record, "v2.0.0", v2)
            finally:
                os.chdir(old_cwd)

            self.assertEqual((root / "app.txt").read_text(), "v2\n")
            self.assertTrue((root / ".github" / "workflows" / "justin-bundle.yml").exists())
            self.assertFalse((root / ".github" / "workflows" / "release.yml").exists())
            self.assertFalse((root / ".github" / "workflows" / "new-upstream.yml").exists())
            self.assertEqual(json.loads((root / record_path).read_text()), {"tag": "v2.0.0", "commit": v2})
            self.assertEqual(run("status", "--porcelain"), "")


if __name__ == "__main__":
    unittest.main()
