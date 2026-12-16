#!/usr/bin/env python3
"""Run independent Harbor nop/Oracle baselines and require the expected rewards."""
import argparse
import json
from pathlib import Path
import subprocess
import uuid

ROOT = Path(__file__).resolve().parents[1]


def check_result(job, expected):
    results = sorted(Path(job).glob("*/result.json"))
    if len(results) != 1:
        raise ValueError(f"Expected one trial result in {job}; got {len(results)}")
    data = json.loads(results[0].read_text())
    if data.get("exception_info") is not None:
        raise ValueError(f"Trial had an exception: {results[0]}")
    rewards = (data.get("verifier_result") or {}).get("rewards") or {}
    reward = rewards.get("reward")
    if type(reward) not in (int, float) or reward != expected:
        raise ValueError(f"Expected reward {expected}, got {reward!r}: {results[0]}")
    return results[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", type=Path, required=True)
    parser.add_argument("--baseline", choices=("nop", "oracle", "both"), default="both")
    parser.add_argument("--jobs-dir", type=Path, default=ROOT / "artifacts/harbor-jobs")
    args = parser.parse_args()
    task = args.task.resolve()
    if not (task / "task.toml").is_file():
        parser.error("Task directory does not contain task.toml")
    if args.baseline in ("oracle", "both") and not (task / "solution/solve.sh").is_file():
        parser.error("Oracle requires explicit solution/solve.sh; export with --solution-dir")
    jobs = args.jobs_dir.resolve()
    jobs.mkdir(parents=True, exist_ok=True)
    names = ["nop", "oracle"] if args.baseline == "both" else [args.baseline]
    try:
        for agent in names:
            name = f"{task.name}-{agent}-{uuid.uuid4().hex[:10]}"
            subprocess.run(["harbor", "run", "-p", str(task), "-a", agent,
                            "-k", "1", "-n", "1", "--jobs-dir", str(jobs),
                            "--job-name", name], check=True)
            path = check_result(jobs / name, 0 if agent == "nop" else 1)
            print(f"PASS {agent}: {path}", flush=True)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Baseline validation failed: {exc}\n")


if __name__ == "__main__":
    main()
