# Test the tmux pilot from a fresh terminal

Run each block separately. The current pilot has four Terminal-Bench 2.1 seeds.

## 1. Open the experiment worktree

```bash
cd /mnt/18f3044b-5d9f-4d98-8083-e88a3cf4ab35/2026_projects/121626-mas-tbench-gen-test/tbench-tmux-pilot
git branch --show-current
uv run python scripts/tmux_pipeline.py prepare
uv run python scripts/tmux_pipeline.py status
```

Expect `experiment/tmux-pipeline` and four pending seeds if nobody has started
Idea. Running `prepare` again preserves progress.

## 2. Check the saved gateway

```bash
uv run python -c 'from scripts.configure_gateway import ENV_FILE, claude_environment; print("Model:", claude_environment()["ANTHROPIC_MODEL"]); print("Settings file:", ENV_FILE.name)'
```

Expect your configured model ID. If the settings file is missing in a new worktree, run setup and
enter the key at the hidden prompt. Workers load the file automatically.

```bash
uv run python scripts/configure_gateway.py http://your-inference-host:8001/v1
```

Check that the gateway delivers a complete Anthropic event stream before
running a Claude worker. This probe uses the saved credentials and makes a
short request without claiming a seed.

```bash
uv run python scripts/configure_gateway.py --check-stream
```

Optional read-only Claude Code check. This uses the worker reasoning settings,
but limits the output budget and disables retries for the diagnostic request.

```bash
uv run python - <<'PY'
import json
import os
import subprocess

from scripts.configure_gateway import claude_environment
from scripts.tmux_pipeline import THINKING_SETTINGS

if not os.path.isfile("README.md"):
    raise SystemExit("Run this from the experiment worktree")
env = claude_environment()
env.pop("CLAUDECODE", None)
env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = "1024"
env["CLAUDE_CODE_MAX_RETRIES"] = "0"
try:
    result = subprocess.run([
        "claude", "--print", "--model", env["ANTHROPIC_MODEL"],
        "--verbose", "--settings", json.dumps(THINKING_SETTINGS),
        "--output-format", "stream-json", "--include-partial-messages",
        "--allowedTools", "Read", "--tools", "Read",
        "--", "Read README.md and report its first Markdown heading.",
    ], env=env, stdin=subprocess.DEVNULL, timeout=120)
except subprocess.TimeoutExpired:
    raise SystemExit("Claude Code timed out before completing the check")
raise SystemExit(result.returncode)
PY
```

Look for a `Read` tool call and a final result. The initial `system/init` and
`requesting` events show Claude Code startup. Claude Code may log
`unrecognized_model` for a custom model ID even when the gateway recognizes
it. If the API stream check succeeds but the Claude Code check stalls, the
remaining problem is with the larger Claude request or its tool interaction.
If the Claude Code check succeeds and the gateway returns reasoning, look for
`thinking` or `thinking_delta` events. Resolve a failed check before starting
workers.

## 3. Start one stage at a time

Start Idea and copy the **tmux attach command** it prints.

```bash
uv run python scripts/tmux_pipeline.py start idea --workers 2
```

Use **Ctrl+B, then D** to detach and return to your shell. Check status after
both workers exit. Continue when the Idea queue has drained and drafts are
pending.

```bash
uv run python scripts/tmux_pipeline.py status
docker info
uv run python scripts/tmux_pipeline.py start build --workers 2
```

Attach using the command printed for Build. When the build queue has drained
and review tasks are pending, start Review.

```bash
uv run python scripts/tmux_pipeline.py status
uv run python scripts/tmux_pipeline.py start review --workers 2
```

## 4. Check results or recover a claim

```bash
uv run python scripts/tmux_pipeline.py status
find state/tmux-pilot/workers -type f \( -name worker.json -o -name pane.log \) -print
```

Each `worker.json` records the launch arguments and exit code. Read the adjacent
`pane.log` to see the streamed output. If a worker exited with a claim, inspect
its log and any files it created, then release claims belonging to exited
workers and restart the same stage.

```bash
uv run python scripts/tmux_pipeline.py recover
uv run python scripts/tmux_pipeline.py status
```

See the [full runbook](local-claude-code.md#run-the-four-seed-tmux-pilot) for
gateway troubleshooting and the original manual role commands.
