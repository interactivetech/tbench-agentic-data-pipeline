import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from init_seed_tasks import extract_task_data, import_seed_tasks
from task_manager.task_manager import TaskManager
from scripts import smoke_test_tbench21 as smoke


class SeedImporterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / "state.json"

    def put(self, directory, name, text):
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def legacy(self):
        task = self.root / "legacy-example"
        self.put(task, "task.yaml", "instruction: test legacy\n")
        self.put(task, "Dockerfile", "# notice\nFROM python:3.11\n")
        self.put(task, "tests/test_outputs.py", "def test_example(): pass\n")
        return task

    def harbor(self):
        task = self.root / "harbor-example"
        self.put(task, "instruction.md", "Example instruction\n")
        self.put(task, "task.toml", '[environment]\ndocker_image = "example:test"\n')
        self.put(task, "environment/Dockerfile", "# notice\nFROM python:3.11\n")
        self.put(task, "environment/data/a.csv", "a,b\n1,2\n")
        self.put(task, "tests/test.sh", "#!/bin/sh\n")
        self.put(task, "tests/nested/test_outputs.py", "def test_example(): pass\n")
        self.put(task, "solution/solve.sh", "should not be imported\n")
        return task

    def test_both_layouts_and_repeat_import(self):
        self.legacy()
        harbor = self.harbor()
        data = extract_task_data(harbor)
        self.assertEqual(data["task_format"], "harbor")
        self.assertIn("Example instruction", data["task_yaml"])
        self.assertIn("# notice", data["dockerfile"])
        self.assertIn("data/a.csv", data["environment_files"])
        self.assertEqual(set(data["test_files"]), {"test.sh", "nested/test_outputs.py"})
        self.assertNotIn("should not be imported", str(data))
        self.assertTrue(data["evaluation_only"])
        created, skipped, summary = import_seed_tasks(self.root, self.state)
        self.assertEqual(len(created), 2)
        self.assertEqual(skipped, [])
        self.assertEqual(summary["total_tasks"], 2)
        created, skipped, _ = import_seed_tasks(self.root, self.state)
        self.assertEqual(created, [])
        self.assertCountEqual(skipped, ["legacy-example", "harbor-example"])

    def test_select_single_task_and_claim(self):
        self.legacy()
        self.harbor()
        created, _, _ = import_seed_tasks(self.root, self.state, "harbor-example")
        tm = TaskManager(self.state)
        task = tm.get_next_task("test", ["seed_dp"])
        self.assertEqual(task["id"], created[0][0])
        self.assertEqual(task["data"]["task_name"], "harbor-example")
        self.assertIsNone(tm.get_next_task("other", ["seed_dp"]))

    def test_reject_missing_task_and_verifier(self):
        with self.assertRaises(ValueError):
            import_seed_tasks(self.root, self.state)
        task = self.harbor()
        (task / "tests/test.sh").unlink()
        (task / "tests/nested/test_outputs.py").unlink()
        with self.assertRaises(ValueError):
            import_seed_tasks(task, self.state)
        self.assertFalse(self.state.exists())

    def test_image_only_and_legacy_original_fields(self):
        task = self.harbor()
        (task / "environment/Dockerfile").unlink()
        data = extract_task_data(task)
        self.assertIsNone(data["dockerfile"])
        self.assertEqual(data["docker_image"], "example:test")
        legacy = extract_task_data(self.legacy())
        self.assertEqual(legacy["task_yaml"], "instruction: test legacy\n")
        self.assertEqual(legacy["task_format"], "legacy")


    def test_sparse_pull_at_pinned_revision_excludes_solution(self):
        origin = self.root / "upstream"
        origin.mkdir()
        subprocess.run(["git", "-C", str(origin), "init", "-q"], check=True)
        # Exercise an actual filtered fetch, not a local server that silently
        # ignores blob filtering.
        smoke.git(origin, "config", "uploadpack.allowFilter", "true")
        smoke.git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
        task = origin / smoke.TASK_REL
        for name, value in {
            "instruction.md": "fixture",
            "task.toml": "[environment]",
            "environment/Dockerfile": "FROM scratch",
            "tests/test.sh": "exit 0",
            "solution/solve.sh": "oracle",
            "README.md": "readme",
        }.items():
            self.put(task, name, value)
        smoke.git(origin, "add", ".")
        smoke.git(origin, "-c", "user.name=Smoke Test", "-c",
                  "user.email=smoke@example.invalid", "commit", "-qm", "fixture")
        with patch.object(smoke, "UPSTREAM", origin.as_uri()), patch.object(
                smoke, "REVISION", smoke.git(origin, "rev-parse", "HEAD")):
            real_git = smoke.git

            def older_git(cache, *args):
                # Reproduce the reported failure if --filter is passed before
                # a partial-clone extension has been registered.
                if args[:1] == ("fetch",) and "--filter=blob:none" in args:
                    self.assertEqual(real_git(cache, "config", "--local", "--get",
                                              "core.repositoryformatversion"), "1")
                    self.assertEqual(real_git(cache, "config", "--local", "--get",
                                              "extensions.partialClone"), "origin")
                    self.assertEqual(real_git(cache, "config", "--local", "--get",
                                              "remote.origin.promisor"), "true")
                return real_git(cache, *args)

            with patch.object(smoke, "git", side_effect=older_git):
                for name in ("fresh-cache", "failed-cache"):
                    with self.subTest(cache=name):
                        cache = self.root / name
                        if name == "failed-cache":
                            # Re-create a cache left by the old script after
                            # the first fetch failed, with no partial clone.
                            cache.mkdir()
                            real_git(cache, "init", "-q")
                            real_git(cache, "remote", "add", "origin", origin.as_uri())
                            real_git(cache, "sparse-checkout", "init", "--no-cone")
                        checkout = smoke.pull_task(cache)
                        self.assertTrue((checkout / "instruction.md").is_file())
                        self.assertTrue((checkout / "environment/Dockerfile").is_file())
                        self.assertTrue((checkout / "tests/test.sh").is_file())
                        self.assertFalse((checkout / "solution").exists())
                        self.assertEqual(smoke.pull_task(cache), checkout)


if __name__ == "__main__":
    unittest.main()

