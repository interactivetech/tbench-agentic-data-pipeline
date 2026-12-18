import contextlib
import csv
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

from agents.dp_builder_workspace.add_dp_to_review import STANDARD_COLUMNS, submit_managed
from data_pipeline import DataPipeline
from scripts import tmux_pipeline as pilot
from shared_tools.pipeline_lock import serialize_updates
from task_manager.task_manager import TaskManager


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / "queue.json"
        self.queue = TaskManager(self.state, task_timeout_hours=None)

    def test_claim_ownership_and_review_handoff_retry(self):
        draft = self.queue.create_task("draft_dp", {})
        stage = self.root / "staging.csv"
        review = self.root / "review.csv"
        artifacts = self.root / "artifacts"
        with stage.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=STANDARD_COLUMNS)
            writer.writeheader()
            writer.writerow(dict(task_id=draft, additional_files="{}", test_weights="{}"))

        with patch.dict(os.environ, PIPELINE_STATE_FILE=str(self.state),
                        PIPELINE_ARTIFACTS_DIR=str(artifacts), PIPELINE_WORKER_ID="a"):
            self.assertEqual(DataPipeline().cmd_next("draft_dp")["task"]["id"], draft)
        with patch.dict(os.environ, PIPELINE_STATE_FILE=str(self.state),
                        PIPELINE_ARTIFACTS_DIR=str(artifacts), PIPELINE_WORKER_ID="b"):
            worker = DataPipeline()
            self.assertEqual(worker.cmd_next("draft_dp")["status"], "no_tasks")
            self.assertEqual(worker.cmd_complete(draft, "completed")["status"], "error")
            self.assertEqual(worker.cmd_release(draft)["status"], "error")

        with patch.dict(os.environ, PIPELINE_STATE_FILE=str(self.state)):
            with patch.object(TaskManager, "submit_for_review", side_effect=OSError("interrupted")):
                with self.assertRaises(OSError):
                    submit_managed(draft, stage, review, artifacts, "a")
            review_id = submit_managed(draft, stage, review, artifacts, "a")
            self.assertEqual(submit_managed(draft, stage, review, artifacts, "a"), review_id)
        self.assertEqual(self.queue.get_task(draft)["status"], "completed")
        self.assertEqual(self.queue.get_task(review_id)["parent_id"], draft)
        with review.open() as handle:
            self.assertEqual([row["task_id"] for row in csv.DictReader(handle)], [draft])

    def test_shared_lock_covers_read_and_write(self):
        path = self.root / "rows"
        path.write_text("")

        @serialize_updates
        def update(value):
            contents = path.read_text()
            time.sleep(0.02)
            path.write_text(contents + value)

        with patch.dict(os.environ, PIPELINE_CSV_LOCK=str(self.root / "csv.lock")):
            with ThreadPoolExecutor(max_workers=2) as workers:
                list(workers.map(update, ("a", "b")))
        self.assertEqual(sorted(path.read_text()), ["a", "b"])

    def test_worker_requests_visible_thinking_and_live_partial_events(self):
        settings = dict(ANTHROPIC_BASE_URL="http://gateway.invalid", ANTHROPIC_MODEL="test-model")
        with patch.object(pilot, "claude_environment", return_value=settings), patch.object(
                pilot.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"):
            interactive, _, _ = pilot.worker_command("idea")
            args, _, _ = pilot.worker_command("idea", headless=True, permission_mode="acceptEdits")
        self.assertNotIn("--print", interactive)
        self.assertNotIn("--output-format", interactive)
        self.assertEqual(interactive[interactive.index("--permission-mode") + 1], "auto")
        self.assertEqual(args[args.index("--permission-mode") + 1], "acceptEdits")
        self.assertEqual(json.loads(args[args.index("--settings") + 1]), {
            "alwaysThinkingEnabled": True,
            "showThinkingSummaries": True,
        })
        self.assertIn("--verbose", args)
        self.assertIn("--include-partial-messages", args)
        self.assertEqual(args[args.index("--output-format") + 1], "stream-json")

    def test_reset_archives_runtime_files_and_keeps_gateway(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        run = self.root / "state" / "tmux-pilot"
        run.mkdir(parents=True)
        (run / "queue.json").write_text("{}")
        settings = self.root / ".env.tmux-pilot"
        settings.touch()
        with patch.multiple(pilot, ROOT=self.root, RUN=run, ENV_FILE=settings), patch.object(
                pilot, "stop"), patch.object(pilot, "live_panes", return_value={"worker"}):
            with self.assertRaisesRegex(ValueError, "Stop the pilot"):
                pilot.reset()
        self.assertTrue(run.exists())
        with patch.multiple(pilot, ROOT=self.root, RUN=run, ENV_FILE=settings), patch.object(
                pilot, "stop"), patch.object(pilot, "live_panes", return_value=set()), contextlib.redirect_stdout(io.StringIO()):
            pilot.reset()
        self.assertFalse(run.exists())
        self.assertTrue(settings.exists())
        archive = self.root / "state" / "tmux-pilot-archive"
        self.assertEqual(len(list(archive.glob("*/state/tmux-pilot/queue.json"))), 1)

    @unittest.skipUnless(shutil.which("tmux"), "tmux is unavailable")
    def test_tmux_logs_status_and_manual_stage_gate(self):
        seed = self.queue.create_task("seed_dp", {})
        socket = "tbench-test-" + uuid4().hex[:12]
        with patch.multiple(pilot, RUN=self.root, STATE=self.state, SOCKET=socket):
            try:
                def stub(_stage):
                    return [sys.executable, "-c", "import time; print('stub tty:', __import__('sys').stdin.isatty(), flush=True); "
                            "time.sleep(2)"], "stub-model", "http://local"

                with contextlib.redirect_stdout(io.StringIO()):
                    pilot.start("idea", 2, command_factory=stub)
                self.assertEqual(len(pilot.manifest_paths()), 2)
                self.assertEqual(len(pilot.live_panes()), 2)
                panes = pilot.tmux("list-panes", "-t", pilot.SESSION,
                                   "-F", "#{pane_left} #{pane_top}").stdout.splitlines()
                lefts, tops = zip(*(line.split() for line in panes))
                self.assertEqual(len(set(lefts)), 2)
                self.assertEqual(len(set(tops)), 1)
                with self.assertRaisesRegex(ValueError, "still running"):
                    pilot.start("idea", 1, command_factory=stub)
                with self.assertRaisesRegex(ValueError, "earlier stage"):
                    pilot.start("build", 1, command_factory=stub)
                worker = json.loads(pilot.manifest_paths()[0].read_text())["worker"]
                self.queue.get_next_task(worker, ["seed_dp"])
                pilot.recover()
                self.assertEqual(self.queue.get_task(seed)["status"], "in_progress")
                deadline = time.monotonic() + 10
                while pilot.live_panes() and time.monotonic() < deadline:
                    time.sleep(0.1)
                self.assertFalse(pilot.live_panes())
                with contextlib.redirect_stdout(io.StringIO()):
                    pilot.recover()
                self.assertEqual(self.queue.get_task(seed)["status"], "pending")
                for manifest in pilot.manifest_paths():
                    self.assertEqual(json.loads(manifest.read_text())["exit_code"], 0)
                    self.assertIn("stub tty: True", manifest.with_name("pane.log").read_text())
            finally:
                pilot.tmux("kill-server", check=False)


if __name__ == "__main__":
    unittest.main()
