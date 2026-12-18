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
            with patch.object(stable, "RECORD", path), patch.object(stable, "git", return_value="a" * 40), patch.object(
                stable, "merge_tree", side_effect=subprocess.CalledProcessError(1, ["git", "merge-tree"], "core/conflict.go")
            ):
                with self.assertRaises(subprocess.CalledProcessError):
                    stable.integrate(record, "v2.0.0", "b" * 40)
            self.assertEqual(path.read_text(), original)

    def test_cross_branch_minor_release_ignores_prior_stable_backports(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = init_test_repo(root)

            (root / ".github" / "workflows").mkdir(parents=True)
            (root / ".github" / "workflows" / "release.yml").write_text("name: upstream base\n")
            (root / "VERSION").write_text("v2.1.0\n")
            (root / "upstream.txt").write_text("base\n")
            (root / "fork.txt").write_text("base\n")
            run("add", ".")
            run("commit", "-m", "upstream base")

            # Upstream cuts stable-2.1 and adds a backport + version bump for v2.1.2.
            run("checkout", "-b", "stable-2.1")
            (root / "VERSION").write_text("v2.1.2\n")
            (root / "upstream.txt").write_text("backport on stable-2.1\n")
            run("add", ".")
            run("commit", "-m", "upstream v2.1.2")
            v212 = run("rev-parse", "HEAD")

            # Fork bases justin-stable on v2.1.2 with its own feature and CI.
            run("checkout", "-b", "justin-stable")
            run("rm", ".github/workflows/release.yml")
            (root / ".github" / "justin").mkdir(parents=True, exist_ok=True)
            (root / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
            record_path = Path(".github/justin/upstream-stable.json")
            record = {"tag": "v2.1.2", "commit": v212}
            (root / record_path).write_text(json.dumps(record, indent=2) + "\n")
            (root / ".github" / "workflows" / "justin-bundle.yml").write_text("name: fork\n")
            (root / "fork.txt").write_text("fork change\n")
            run("add", ".")
            run("commit", "-m", "fork setup")
            prev_head = run("rev-parse", "HEAD")

            # Upstream master diverges from stable-2.1 and cuts v2.2.0 touching the same upstream files.
            run("checkout", "upstream")
            (root / ".github" / "workflows" / "release.yml").write_text("name: upstream v2.2.0\n")
            (root / "VERSION").write_text("v2.2.0\n")
            (root / "upstream.txt").write_text("master v2.2.0\n")
            run("add", ".")
            run("commit", "-m", "upstream v2.2.0")
            v220 = run("rev-parse", "HEAD")

            run("checkout", "justin-stable")
            old_cwd = os.getcwd()
            try:
                os.chdir(root)
                stable.integrate(record, "v2.2.0", v220)
                stable.validate_record(json.loads((root / record_path).read_text()))
            finally:
                os.chdir(old_cwd)

            self.assertEqual((root / "VERSION").read_text(), "v2.2.0\n")
            self.assertEqual((root / "upstream.txt").read_text(), "master v2.2.0\n")
            self.assertEqual((root / "fork.txt").read_text(), "fork change\n")
            self.assertTrue((root / ".github" / "workflows" / "justin-bundle.yml").exists())
            self.assertFalse((root / ".github" / "workflows" / "release.yml").exists())
            self.assertEqual(json.loads((root / record_path).read_text()), {"tag": "v2.2.0", "commit": v220})
            parents = run("rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
            self.assertEqual(parents, [prev_head, v220])
            self.assertEqual(run("status", "--porcelain"), "")

    def test_unrelated_history_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = init_test_repo(root)

            (root / "app.txt").write_text("v1\n")
            run("add", ".")
            run("commit", "-m", "v1")
            v1 = run("rev-parse", "HEAD")

            run("checkout", "--orphan", "other")
            run("rm", "-rf", ".")
            (root / "other.txt").write_text("unrelated\n")
            run("add", ".")
            run("commit", "-m", "unrelated")
            other = run("rev-parse", "HEAD")

            run("checkout", "upstream")
            old_cwd = os.getcwd()
            try:
                os.chdir(root)
                with self.assertRaises(subprocess.CalledProcessError):
                    stable.integrate({"tag": "v1.0.0", "commit": v1}, "v2.0.0", other)
            finally:
                os.chdir(old_cwd)

    def test_divergent_patch_release_on_same_minor_line_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = init_test_repo(root)

            (root / "app.txt").write_text("base\n")
            run("add", ".")
            run("commit", "-m", "base")

            run("checkout", "-b", "stable-2.1")
            (root / "app.txt").write_text("v2.1.1\n")
            run("add", ".")
            run("commit", "-m", "v2.1.1")
            v211 = run("rev-parse", "HEAD")

            run("checkout", "upstream")
            (root / "app.txt").write_text("divergent v2.1.2\n")
            run("add", ".")
            run("commit", "-m", "divergent v2.1.2")
            v212 = run("rev-parse", "HEAD")

            run("checkout", "stable-2.1")
            old_cwd = os.getcwd()
            try:
                os.chdir(root)
                with self.assertRaises(subprocess.CalledProcessError):
                    stable.integrate({"tag": "v2.1.1", "commit": v211}, "v2.1.2", v212)
            finally:
                os.chdir(old_cwd)

    def test_untracked_file_conflict_aborts_merge_without_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = init_test_repo(root)

            (root / "app.txt").write_text("v1\n")
            run("add", ".")
            run("commit", "-m", "v1.0.0")
            v1 = run("rev-parse", "HEAD")

            run("checkout", "-b", "justin-stable")
            (root / ".github" / "justin").mkdir(parents=True)
            record = {"tag": "v1.0.0", "commit": v1}
            (root / ".github" / "justin" / "upstream-stable.json").write_text(json.dumps(record, indent=2) + "\n")
            run("add", ".")
            run("commit", "-m", "fork setup")

            run("checkout", "upstream")
            (root / "incoming.txt").write_text("from upstream\n")
            run("add", ".")
            run("commit", "-m", "v1.0.1")
            v101 = run("rev-parse", "HEAD")

            run("checkout", "justin-stable")
            (root / "incoming.txt").write_text("local untracked\n")
            old_cwd = os.getcwd()
            try:
                os.chdir(root)
                with self.assertRaises(subprocess.CalledProcessError):
                    stable.integrate(record, "v1.0.1", v101)
            finally:
                os.chdir(old_cwd)

            self.assertEqual((root / "incoming.txt").read_text(), "local untracked\n")
            self.assertFalse((root / ".git" / "MERGE_HEAD").exists())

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
