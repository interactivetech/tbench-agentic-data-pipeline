import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest

from scripts.export_harbor_task import export_task, safe_relative
from scripts.harbor_grade import grade
from scripts.validate_harbor_task import check_result

TASK = "draft_dp_test"
TESTS = ("from pathlib import Path\n\n"
         "def expected():\n    return 'fixed'\n\n"
         "def test_a():\n    assert Path('/app/value').read_text() == expected()\n"
         "def test_b():\n    assert Path('/app/value').read_text().startswith('fixed')\n")
WEIGHTS = {"test_a": 0.4, "test_b": 0.6}


class HarborExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.csv = self.root / "approved.csv"
        self.row = {"task_id": TASK, "prompt": "Fix /app/value.",
                    "dockerfile": "FROM python:3.12-slim\nWORKDIR /app\nCOPY data/value value\n",
                    "test_functions": TESTS, "test_weights": json.dumps(WEIGHTS),
                    "additional_files": json.dumps({"data/value": "broken"}),
                    "difficulty": "hard", "category": "debugging", "tags": "cli|debugging"}
        self.write_csv()

    def write_csv(self, count=1):
        with self.csv.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=self.row)
            writer.writeheader()
            for _ in range(count):
                writer.writerow(self.row)

    def export(self, **kwargs):
        return export_task(self.csv, TASK, self.root / "output", **kwargs)

    def test_task_layout_and_original_data(self):
        # Large fixture exercises csv.field_size_limit.
        payload = "x" * 150000
        self.row["additional_files"] = json.dumps({"data/value": payload})
        self.write_csv()
        before = self.csv.read_bytes()
        task = self.export()
        config = tomllib.loads((task / "task.toml").read_text())
        self.assertEqual(config["schema_version"], "1.1")
        self.assertTrue(config["metadata"]["evaluation_only"])
        self.assertEqual((task / "environment/data/value").read_text(), payload)
        self.assertEqual((task / "instruction.md").read_text(), self.row["prompt"])
        self.assertEqual((task / "tests/test_outputs.py").read_text(), TESTS)
        self.assertEqual((task / "environment/Dockerfile").read_text(), self.row["dockerfile"])
        self.assertFalse((task / "solution").exists())
        self.assertFalse((task / "environment/tests").exists())
        self.assertTrue(os.access(task / "tests/test.sh", os.X_OK))
        subprocess.run(["bash", "-n", str(task / "tests/test.sh")], check=True)
        self.assertEqual(self.csv.read_bytes(), before)
        with self.assertRaises(FileExistsError):
            self.export()

    def test_explicit_solution_is_outside_environment(self):
        oracle = self.root / "private-reference"
        oracle.mkdir()
        (oracle / "solve.sh").write_text("#!/bin/bash\nprintf fixed >/app/value\n")
        (oracle / "fixed.txt").write_text("fixed")
        task = self.export(solution_dir=oracle)
        self.assertEqual((task / "solution/fixed.txt").read_text(), "fixed")
        self.assertTrue(os.access(task / "solution/solve.sh", os.X_OK))
        self.assertFalse((task / "environment/fixed.txt").exists())
        solver = export_task(self.csv, TASK, self.root / "solver")
        self.assertFalse((solver / "solution").exists())
        for rel in ("instruction.md", "task.toml", "environment/Dockerfile",
                    "environment/data/value", "tests/test.sh", "tests/test_outputs.py"):
            self.assertEqual((task / rel).read_bytes(), (solver / rel).read_bytes())

    def test_reject_solution_symlink(self):
        oracle = self.root / "private-reference"
        oracle.mkdir()
        (oracle / "solve.sh").symlink_to(self.csv)
        with self.assertRaises(ValueError):
            self.export(solution_dir=oracle)
        self.assertFalse((self.root / "output" / TASK).exists())

    def test_unsafe_context_paths(self):
        for path in ("../escape", "/abs", "a/../b", "C:/drive", "a\\b",
                     "Dockerfile", ".dockerignore", "tests/test.py", "_scratch/fix.go",
                     "sub/.history/x", "solution/solve.sh", ".env.local"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                safe_relative(path, context=True)
        self.row["additional_files"] = json.dumps({"../escape": "bad"})
        self.write_csv()
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse((self.root / "escape").exists())

    def test_reject_missing_duplicate_and_bad_weights(self):
        for count in (0, 2):
            self.write_csv(count)
            with self.assertRaises(ValueError):
                self.export()
        for weights in ({"test_a": 1}, {"test_a": 0.5, "test_b": 0.3},
                        {"test_a": True, "test_b": 0.1}):
            self.row["test_weights"] = json.dumps(weights)
            self.write_csv()
            with self.assertRaises(ValueError):
                self.export()

    def test_grader_report_and_stale_reward(self):
        task = self.export()
        log = self.root / "logs"
        log.mkdir()
        report = log / "pytest.xml"
        for markup, status, reward in [
            ('<testcase name="test_a"/><testcase name="test_b"/>', 0, "1"),
            ('<testcase name="test_a"><failure/></testcase><testcase name="test_b"/>', 1, "0"),
            ('<testcase name="test_a"><failure/></testcase><testcase name="test_b"><failure/></testcase>', 1, "0"),
            ('<testcase name="test_a"/><testcase name="test_b"><skipped/></testcase>', 0, None),
            ('<testcase name="test_a"/><testcase name="test_b"><error/></testcase>', 1, None),
            ('<testcase name="test_a"/>', 0, None),
            ('', 5, None),
            ('<testcase name="test_a"/><testcase name="test_b"/>', 1, None),
        ]:
            with self.subTest(markup=markup, status=status):
                report.write_text(f"<testsuites><testsuite>{markup}</testsuite></testsuites>")
                (log / "reward.txt").write_text("stale")
                run = subprocess.run([sys.executable, str(task / "tests/grade.py"),
                                      str(task / "tests/weights.json"), str(log), str(status)],
                                     capture_output=True)
                if reward is None:
                    self.assertNotEqual(run.returncode, 0)
                    self.assertFalse((log / "reward.txt").exists())
                else:
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertEqual((log / "reward.txt").read_text().strip(), reward)

    def test_parametrized_cases(self):
        xml = self.root / "report.xml"
        xml.write_text('<testsuite><testcase name="test_a[x]"/><testcase name="test_a[y]">'
                       '<failure/></testcase><testcase name="test_b"/></testsuite>')
        self.assertEqual(grade(WEIGHTS, xml, 1),
                         {"reward": 0, "weighted_score": 0.6,
                          "tests": {"test_a": False, "test_b": True}})

    def test_trial_result_requires_real_reward_without_exception(self):
        job = self.root / "job"
        trial = job / "trial"
        trial.mkdir(parents=True)
        result = trial / "result.json"
        for score in (0, 1):
            result.write_text(json.dumps({"verifier_result": {"rewards": {"reward": score}},
                                          "exception_info": None}))
            self.assertEqual(check_result(job, score), result)
            with self.assertRaises(ValueError):
                check_result(job, 1 - score)
        for data in ({"verifier_result": None},
                     {"verifier_result": {"rewards": {"reward": False}}},
                     {"verifier_result": {"rewards": {"reward": 0}}, "exception_info": {"type": "error"}}):
            result.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                check_result(job, 0)


if __name__ == "__main__":
    unittest.main()
