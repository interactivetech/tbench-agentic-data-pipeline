#!/usr/bin/env python3
"""Exercise Harbor stage against a tiny independent synthetic debugging task."""
import argparse
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from export_harbor_task import export_task

ROOT = Path(__file__).resolve().parents[1]
TASK_ID = "draft_dp_harbor_smoke"


def prepare(root):
    root.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="run-", dir=root))
    csv_path = run / "approved-fixture.csv"
    row = {
        "task_id": TASK_ID,
        "prompt": "Fix /app/total.py to print the sum of the integers in /app/values.json.",
        "dockerfile": ("FROM python:3.12-slim\nWORKDIR /app\n"
                       "RUN pip install --no-cache-dir pytest==8.4.1\n"
                       "COPY total.py values.json /app/\n"),
        "additional_files": json.dumps({
            "total.py": 'import json\nprint(-sum(json.load(open("/app/values.json"))))\n',
            "values.json": "[5, 7, 11]\n",
        }),
        "test_functions": ("import json\nimport subprocess\n"
                           "def test_total():\n"
                           '    with open("/app/values.json") as f:\n'
                           "        expected = sum(json.load(f))\n"
                           '    assert int(subprocess.check_output(["python3", "/app/total.py"])) == expected\n'),
        "test_weights": '{"test_total": 1.0}',
        "difficulty": "easy", "category": "debugging", "tags": "debugging|cli",
    }
    with csv_path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=row)
        writer.writeheader()
        writer.writerow(row)
    reference = run / "reference"
    reference.mkdir()
    (reference / "solve.sh").write_text("""#!/bin/bash
set -euo pipefail
sed -i 's/print(-sum/print(sum/' /app/total.py
""")
    task = export_task(csv_path, TASK_ID, run / "tasks", reference)
    return run, task


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--output-root", type=Path, default=ROOT / "artifacts/harbor-smoke")
    args = parser.parse_args()
    run, task = prepare(args.output_root)
    print(f"Prepared synthetic task: {task}", flush=True)
    if not args.prepare_only:
        subprocess.run([sys.executable, str(ROOT / "scripts/validate_harbor_task.py"),
                        "--task", str(task), "--jobs-dir", str(run / "jobs")], check=True)


if __name__ == "__main__":
    main()
