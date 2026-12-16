# Stage 4: Harbor export and independent evaluation

This is a **local evaluation-only** stage after Idea → Builder → Review.
It is deliberately not another generation agent and does not modify the task
manager, task queue, approved CSV, or original three workflows.

The exporter reads an approved row from `state/reviewed_experiment.csv`, not
from staging or an agent's scratch directory. Do not use evaluation-derived
outputs for training or publish them as official Terminal-Bench tasks.

## 1. Install Harbor and test the new stage itself

In the checkout containing your completed experiment (stop other agents first):

```bash
git pull --ff-only
uv sync
source .venv/bin/activate
uv run python -m unittest discover -s tests -v

# Harbor is a separate tool, not a pipeline dependency.
uv tool install --python 3.12 'harbor==0.28.0'
export PATH="$HOME/.local/bin:$PATH"
harbor --version
docker info

# A small independent synthetic task. Runs nop and Oracle, no model calls.
uv run python scripts/smoke_test_harbor_export.py
```

Use `--prepare-only` on the smoke script to generate the fixture without Docker
execution. The full smoke must report `PASS nop` (reward 0) and `PASS oracle`
(reward 1). It keeps its own fixture and job results under
`artifacts/harbor-smoke/` and never touches the live experiment queue.

## 2. Export the approved datapoint and run the negative baseline

The example uses the approved draft from the inventory reconciliation
experiment. Substitute your actual approved ID on future runs.

```bash
TASK_ID=draft_dp_37b09e60
export PIPELINE_STATE_FILE="$PWD/state/tbench21-smoke.json"
python data_pipeline.py status

uv run python scripts/export_harbor_task.py --task-id "$TASK_ID"

TASK="$PWD/artifacts/harbor/$TASK_ID"
uv run python scripts/validate_harbor_task.py --task "$TASK" --baseline nop
```

If the successful run used a different state filename, use that filename
instead; the exporter only needs the reviewed CSV in the same checkout.
Use `--csv PATH` for a different approved CSV, and `--output-root PATH` to
export another copy without overwriting existing artifacts. The export layout:

```text
artifacts/harbor/draft_dp_.../
├── instruction.md
├── task.toml
├── environment/
│   ├── Dockerfile
│   └── ...                  # additional_files, unchanged relative context
└── tests/
    ├── test.sh
    ├── test_outputs.py      # original approved Python module, helpers/imports intact
    ├── weights.json
    └── grade.py
```

The exporter uses schema 1.1 like the pinned Terminal-Bench 2.1 seed. It supports
the current builder's raw Python pytest module, top-level weighted test
functions and UTF-8 text fixtures. It rejects invalid weights, unsafe paths,
common private/scratch directory names, reserved paths, and existing output
directories. It never scans the workspace or copies the benchmark cache.
Review the actual Dockerfile, prompt and all fixtures for secrets or embedded
solutions before running: filename checks cannot prove absence of leakage.
Run generated code only in a trusted isolated Docker setup.

The task's initial Docker image must contain Python, pytest and the test's
dependencies. The verifier does not download packages or silently change the
approved Dockerfile. If pytest is missing, return to builder/review and approve
a corrected environment. The original validator sometimes installed pytest
after build, so some old datapoints need this correction.

The verifier executes pytest from the container's working directory, preserving
the complete test module. Harbor receives a **binary reward**: 1 only if every
weighted test passes, otherwise 0 for valid test assertion failures. The
original weights remain available as a diagnostic weighted score in
`verifier/test-summary.json`; they are not Harbor's reward. Missing tests,
skipped tests, collection/setup errors, malformed reports, and unexpected
pytest exit codes do not produce a reward. The baseline runner checks actual
trial result JSON and rejects errors instead of confusing a failed job with 0.

## 3. Package the reference solution privately

An approved CSV does **not** contain a reference solution. The builder may
have kept its fix in a scratch directory. Do not copy the whole scratch
directory or edit the original approved fixture into a solved environment.
Make a dedicated local reference directory:

```bash
mkdir -p "state/oracles/$TASK_ID"
find "shared_workspace/data_points/$TASK_ID" -maxdepth 3 -type f
```

Resume the builder session (use its actual session ID) or create a fresh
Claude Code session with the previously configured local endpoint and ask
it to package the already verified fix, not to change the task or generate
new tests. For example:

```bash
claude --model "$ANTHROPIC_MODEL" --verbose --permission-mode default \
  --settings '{"alwaysThinkingEnabled":true,"showThinkingSummaries":true}' \
  "Package the existing verified reference fix for $TASK_ID into state/oracles/$TASK_ID/.
  Create solve.sh and only the minimal patch/source files necessary.
  solve.sh must apply the correct source fix inside a fresh task container,
  using absolute paths or cd into the actual task directory. Its own files
  will be copied to /solution by Harbor, so resolve them relative to solve.sh.
  Do not hardcode expected outputs, modify tests, modify the original
  datapoint or queue, put a solution into the Docker build context, or modify
  any tracked repository files. Do not claim another task."
```

Review this directory carefully. A real reference solution should solve the
task, not write a reward file or copy expected fixture outputs. If the
builder's original fix was not retained, reconstruct a reference implementation
separately and validate it; do not present it as the original fix.

Export a **separate private** task containing the Oracle and run both baselines:

```bash
uv run python scripts/export_harbor_task.py --task-id "$TASK_ID" \
  --output-root artifacts/harbor-oracle \
  --solution-dir "state/oracles/$TASK_ID"

uv run python scripts/validate_harbor_task.py \
  --task "artifacts/harbor-oracle/$TASK_ID"
```

Harbor builds the initial environment and runs a fresh nop trial (expected
0) then a fresh Oracle trial (expected 1). It uploads solution files only for
Oracle, under `/solution`, and tests only for verification, under `/tests`.
The negative and positive tests use identical instructions, initial environment
and verifier. Do not proceed to a solving trial unless both pass. The runner
prints the individual result paths under `artifacts/harbor-jobs/`.
See [Harbor task format and validation](https://github.com/harbor-framework/harbor/blob/v0.28.0/skills/create-task/SKILL.md).

## 4. Run an independent Claude Code solving agent

Use the solution-free task exported in step 2. Harbor runs Claude Code
inside the task container and executes the verifier after the attempt.
It does not need the generator's Claude Code session or access to the
generator checkout. Configure the same local Anthropic Messages endpoint
as in [the local Claude Code guide](local-claude-code.md). Do not pass raw
credentials as CLI arguments; Harbor can resolve the exported token by
variable name.

```bash
# In the repository root, with the endpoint vars exported:
: "${ANTHROPIC_BASE_URL:?Configure local Anthropic Messages endpoint first}"
: "${ANTHROPIC_AUTH_TOKEN:?Configure local token first}"
: "${ANTHROPIC_MODEL:?Configure exact served model ID first}"
unset ANTHROPIC_API_KEY

time harbor run -p "artifacts/harbor/$TASK_ID" -a claude-code \
  -m "$ANTHROPIC_MODEL" --skip-model-parsing-and-provider-mapping \
  --base-url "$ANTHROPIC_BASE_URL" --api-key-name ANTHROPIC_AUTH_TOKEN \
  --agent-setup-timeout-multiplier 3 \
  -k 1 -n 1 --jobs-dir artifacts/harbor-jobs
```

The first live solver attempt exceeded Harbor's default 360-second agent setup allowance. The multiplier above permits up to 18 minutes for installing and configuring the in-container Claude Code agent, without increasing the task-solving timeout. If setup still fails, inspect the local trial logs and optionally use `--debug`; do not share logs containing credentials. See the [successful experiment report](experiments/2026-12-16-local-qwen-harbor-smoke.md).

These flags are for Harbor 0.28.0. The exact model ID and Messages root URL
must work from **inside Docker**. A loopback proxy URL such as 127.0.0.1
on the host is not reachable via the same loopback address in a container;
configure a private Docker-reachable gateway first. Keep the endpoint
private and use encrypted transport when remote. Harbor/Claude Code may need
network access to install the agent. Do not grant access to the generator
checkout, private reference files, or host credentials. Do not use
auto-confirm flags to bypass approval prompts.

A solver reward of 0 after successful nop/Oracle baselines indicates this
attempt did not solve the task; a reward of 1 indicates verified success.
An infrastructure or verifier error is neither. Inspect the local trial
result and verifier logs. The new stage has no model-specific logic and
does not send your endpoint or key to the repository.

## Limits

- Exported tasks are experimental, not official Terminal-Bench 2.1 dataset entries.
- The generated `task.toml` uses defaults of 30 minutes for the solving agent,
  15 minutes for the verifier and 20 minutes for build, with 2 CPUs, 4 GiB RAM
  and 10 GiB storage. Override the three timeout defaults with
  `--agent-timeout`, `--verifier-timeout` and `--build-timeout`.
- The exporter does not create an oracle automatically, infer package
  dependencies or support arbitrary legacy JSON test encodings.
- All output and reference directories in these examples are ignored by Git.
  Logs may include sensitive inference or task data; keep them local.
- Review and original builder validation are not substitutes for both
  independent Harbor baselines. Adding this stage does not certify a task
  until it passes those runs.
