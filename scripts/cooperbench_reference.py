#!/usr/bin/env python3
"""Run native CooperBench reference trials in a separate local checkout."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time
from urllib.request import Request, urlopen

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--checkout", required=True, type=Path)
    p.add_argument("--repo", default="dottxt_ai_outlines_task")
    p.add_argument("--task", default=1371, type=int)
    p.add_argument("--features", default="1,2")
    p.add_argument("--model", required=True, help="Exact served model ID, without openai/ prefix")
    p.add_argument("--repeats", default=1, type=int)
    p.add_argument("--redis", default="redis://localhost:6379")
    p.add_argument("--output", default=Path("artifacts/cooperbench-reference"), type=Path)
    p.add_argument("--executable", default="cooperbench")
    p.add_argument("--agent-config", type=Path, help="Optional native agent config (do not commit secrets)")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    if a.repeats < 1:
        p.error("repeats must be positive")
    root = a.checkout.resolve()
    if not root.is_dir():
        p.error("checkout does not exist")
    out = a.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    endpoint = os.environ.get("OPENAI_API_BASE")
    key = os.environ.get("OPENAI_API_KEY", "EMPTY")
    if not a.dry_run:
        if not endpoint:
            p.error("Set OPENAI_API_BASE to the local vLLM /v1 URL")
        req = Request(endpoint.rstrip("/") + "/models", headers={"Authorization": "Bearer " + key})
        with urlopen(req, timeout=15) as response:
            ids = [m["id"] for m in json.load(response)["data"]]
        if a.model not in ids:
            p.error("Model ID not advertised by endpoint")
    env = dict(os.environ, OPENAI_API_KEY=key, MSWEA_COST_TRACKING="ignore_errors")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    for i in range(a.repeats):
        for setting in (("solo", "coop") if i % 2 == 0 else ("coop", "solo")):
            name = f"fidelity-{stamp}-{setting}-{i+1}"
            common = ["--name", name, "--repo", a.repo, "--task", str(a.task),
                      "--features", a.features, "--backend", "docker", "--concurrency", "1"]
            run = [a.executable, "run", *common, "--model", "openai/" + a.model,
                   "--agent", "mini_swe_agent_v2", "--setting", setting, "--redis", a.redis]
            if a.agent_config:
                run.extend(["--agent-config", str(a.agent_config.resolve())])
            evaluate = [a.executable, "eval", *common]
            if a.dry_run:
                print(json.dumps([run, evaluate]))
                continue
            trial = out / name
            trial.mkdir()
            meta = dict(name=name, source="real", setting=setting, replicate=i+1, model=a.model,
                        cooperbench_commit=commit, repo=a.repo, task=a.task, features=a.features,
                        log_dir=str(root / "logs" / name), run=run, evaluate=evaluate)
            started = time.monotonic()
            with (trial / "console.log").open("w") as log:
                meta["run_exit"] = subprocess.run(run, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
                meta["solve_seconds"] = time.monotonic() - started
                meta["eval_exit"] = (subprocess.run(evaluate, cwd=root, env=env, stdout=log,
                                                  stderr=subprocess.STDOUT).returncode
                                     if meta["run_exit"] == 0 else None)
            (trial / "manifest.json").write_text(json.dumps(meta, indent=2) + "\n")
            print(json.dumps(meta), flush=True)

if __name__ == "__main__":
    main()
