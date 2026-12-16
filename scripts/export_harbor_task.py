#!/usr/bin/env python3
"""Export one reviewed local experiment datapoint as a Harbor task (no model calls)."""
import argparse
import ast
import csv
import json
import math
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / "state/reviewed_experiment.csv"
OUTPUT = ROOT / "artifacts/harbor"
PRIVATE = {".git", ".history", "_scratch", "scratch", "solution", "oracle",
           "oracles", ".claude", "__pycache__", ".ssh", ".aws"}
TEST_SH = """#!/bin/bash
set -euo pipefail
TEST_DIR="$(cd "$(dirname "$0")" && pwd)"
LOG_DIR="${HARBOR_VERIFIER_LOGS_DIR:-/logs/verifier}"
mkdir -p "$LOG_DIR"
rm -f "$LOG_DIR/reward.txt" "$LOG_DIR/test-summary.json" "$LOG_DIR/pytest.xml"
if command -v python3 >/dev/null; then PYTHON=python3; else PYTHON=python; fi
# The original task environment must contain pytest and its test dependencies.
# An installation/collection error is not a valid zero reward.
"$PYTHON" -m pytest --version
status=0
"$PYTHON" -m pytest -p no:cacheprovider "$TEST_DIR/test_outputs.py" -rA \\
  --junitxml="$LOG_DIR/pytest.xml" || status=$?
"$PYTHON" "$TEST_DIR/grade.py" "$TEST_DIR/weights.json" "$LOG_DIR" "$status"
"""


def read_reviewed(csv_path, task_id):
    # The embedded fixture/test fields may exceed the default 128 KiB CSV limit.
    csv.field_size_limit(sys.maxsize)
    with Path(csv_path).open(newline="", encoding="utf-8") as stream:
        rows = [row for row in csv.DictReader(stream) if row.get("task_id") == task_id]
    if len(rows) != 1:
        raise ValueError(f"Expected exactly one approved row for {task_id}; found {len(rows)}")
    return rows[0]


def safe_relative(name, *, context=False):
    if not isinstance(name, str) or not name or any(c in name for c in "\\:\x00\r\n"):
        raise ValueError(f"Unsafe file path: {name!r}")
    parts = name.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"Unsafe file path: {name!r}")
    if any(p.lower() in PRIVATE or p.lower().startswith(".env") for p in parts):
        raise ValueError(f"Private/scratch file not allowed: {name!r}")
    if context and parts[0].lower() in {"dockerfile", ".dockerignore", "tests",
                                         "test_outputs.py", "tests.py", "weights.json"}:
        raise ValueError(f"Reserved build-context path: {name!r}")
    return PurePosixPath(name)


def validate_tests(code, weights):
    tree = ast.parse(code)
    names = [node.name for node in tree.body
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
             and node.name.startswith("test_")]
    if not names or len(names) != len(set(names)) or set(names) != set(weights):
        raise ValueError("Expected unique top-level pytest test functions matching test_weights")
    if any(type(w) not in (int, float) or not math.isfinite(w) or w <= 0
           for w in weights.values()) or not math.isclose(sum(weights.values()), 1.0,
                                                           abs_tol=1e-6, rel_tol=0):
        raise ValueError("Test weights must be positive numbers summing to one")


def write_text(path, content, executable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    if executable:
        path.chmod(0o755)


def copy_solution(source, dest):
    source = Path(source)
    if source.is_symlink() or not source.is_dir() or not (source / "solve.sh").is_file():
        raise ValueError("Solution directory must contain a regular solve.sh")
    # Explicit directory only. Never copy a builder workspace or _scratch wholesale.
    if source.name.lower() in PRIVATE - {"solution", "oracle", "oracles"}:
        raise ValueError("Provide a dedicated solution directory, not a scratch directory")
    for item in sorted(source.rglob("*")):
        rel = safe_relative(item.relative_to(source).as_posix())
        if item.is_symlink():
            raise ValueError(f"Symlink in solution: {rel}")
        if item.is_dir():
            continue
        if not item.is_file():
            raise ValueError(f"Not a regular solution file: {rel}")
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
    (dest / "solve.sh").chmod(0o755)


def export_task(csv_path, task_id, output_root, solution_dir=None,
                agent_timeout=1800, verifier_timeout=900, build_timeout=1200):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", task_id):
        raise ValueError("Unsafe task ID")
    for value in (agent_timeout, verifier_timeout, build_timeout):
        if type(value) is not int or value <= 0:
            raise ValueError("Timeouts must be positive integers")
    row = read_reviewed(csv_path, task_id)
    for field in ("prompt", "dockerfile", "test_functions", "test_weights"):
        if not (row.get(field) or "").strip():
            raise ValueError(f"Approved row missing {field}")
    files = json.loads(row.get("additional_files") or "{}")
    weights = json.loads(row["test_weights"])
    if not isinstance(files, dict) or not isinstance(weights, dict):
        raise ValueError("additional_files and test_weights must be JSON objects")
    # Preserve the actual pytest module, including imports and shared helpers,
    # rather than extracting/hoisting function code as the older validator does.
    validate_tests(row["test_functions"], weights)
    for name, value in files.items():
        safe_relative(name, context=True)
        if not isinstance(value, str):
            raise ValueError(f"Fixture {name!r} must contain text")
    output_root = Path(output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    destination = output_root / task_id
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Refusing to overwrite {destination}; choose a new output root")
    tags = [tag.strip() for tag in (row.get("tags") or "").split("|") if tag.strip()]
    quote = lambda s: json.dumps(s, ensure_ascii=False)  # TOML basic strings.
    # With no prebuilt docker_image, Harbor builds environment/Dockerfile.
    config = f'''schema_version = "1.1"
artifacts = []

[task]
name = {quote("generated/" + task_id)}
description = "Locally generated and reviewed experimental task."
keywords = {quote(tags)}

[metadata]
difficulty = {quote(row.get("difficulty") or "medium")}
category = {quote(row.get("category") or "other")}
tags = {quote(tags)}
source_task_id = {quote(task_id)}
evaluation_only = true

[agent]
timeout_sec = {float(agent_timeout)}

[verifier]
timeout_sec = {float(verifier_timeout)}

[environment]
build_timeout_sec = {float(build_timeout)}
cpus = 2
memory_mb = 4096
storage_mb = 10240
allow_internet = true
'''
    with tempfile.TemporaryDirectory(prefix=".export-", dir=output_root) as tempdir:
        task = Path(tempdir) / task_id
        write_text(task / "instruction.md", row["prompt"])
        write_text(task / "task.toml", config)
        write_text(task / "environment/Dockerfile", row["dockerfile"])
        for name, content in files.items():
            write_text(task / "environment" / safe_relative(name, context=True), content)
        write_text(task / "tests/test_outputs.py", row["test_functions"])
        write_text(task / "tests/weights.json", json.dumps(weights, indent=2) + "\n")
        write_text(task / "tests/test.sh", TEST_SH, executable=True)
        shutil.copy2(Path(__file__).with_name("harbor_grade.py"), task / "tests/grade.py")
        if solution_dir is not None:
            copy_solution(solution_dir, task / "solution")
        task.rename(destination)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--csv", type=Path, default=CSV,
                        help="Approved experiment CSV (not staging or review)")
    parser.add_argument("--output-root", type=Path, default=OUTPUT)
    parser.add_argument("--solution-dir", type=Path,
                        help="Explicit private directory containing solve.sh; omit for solver export")
    parser.add_argument("--agent-timeout", type=int, default=1800)
    parser.add_argument("--verifier-timeout", type=int, default=900)
    parser.add_argument("--build-timeout", type=int, default=1200)
    args = parser.parse_args()
    try:
        task = export_task(args.csv, args.task_id, args.output_root, args.solution_dir,
                           args.agent_timeout, args.verifier_timeout, args.build_timeout)
    except (ValueError, OSError, SyntaxError) as exc:
        parser.exit(1, f"Export failed: {exc}\n")
    print(f"Exported: {task}")
    print("Oracle included (private)." if args.solution_dir else
          "No oracle included. Suitable for nop or a solving-agent trial.")
    print("Export does not establish solvability. Run Harbor baselines before accepting.")


if __name__ == "__main__":
    main()
