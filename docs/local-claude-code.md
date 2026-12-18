# Use Claude Code with your self-hosted model

The existing idea, builder, and review agent instructions are unchanged. Claude
Code remains the agent runtime: it reads files, runs the pipeline's Python
tools, and coordinates through the task manager. You are only replacing the
model backend, not Claude Code's tool loop.

Claude Code sends Anthropic Messages API requests. Some self-hosted servers
(including compatible versions of vLLM) implement this API in addition to their
OpenAI-compatible API. Try the direct connection first; use the optional
LiteLLM bridge only if the server does not support the Anthropic protocol.

## 1. One-time installation and repository setup

Already installed and cloned the repo? Skip the installers in step 1; begin in the repository root with `git pull --ff-only`, `uv sync`, and `source .venv/bin/activate`. Then follow steps 2–6.

The commands below use Bash on Linux. Install Git and curl using your Linux distribution's package manager (on Debian/Ubuntu: `sudo apt install git curl`). The optional `jq` command is only needed for the streaming JSON example (`sudo apt install jq` on Debian/Ubuntu).

```bash
# Install once, if not already installed.
curl -fsSL https://claude.ai/install.sh | bash
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
claude --version
uv --version

# Clone once; in an existing clone, use git pull --ff-only instead.
git clone https://github.com/interactivetech/tbench-agentic-data-pipeline.git
cd tbench-agentic-data-pipeline
uv sync
source .venv/bin/activate
python --version
```

**Always activate `.venv` in each terminal before starting Claude Code.** `uv run python` activates the environment only for that invocation; the agent workflows invoke `python` directly. Seeing `python: command not found` inside Claude Code means the session did not inherit the virtual environment. Alternatively, launch Claude Code through `uv run claude`.

See the official [Claude Code installation guide](https://code.claude.com/docs/en/setup) and [uv installation guide](https://docs.astral.sh/uv/getting-started/installation/). Docker is required for builder/reviewer validation, not for connecting Claude Code; install it using [Docker's Linux installation guide](https://docs.docker.com/engine/install/) if needed and check it with `docker info`.

## 2. Discover your upstream model (each new terminal)

Set the upstream URL to your actual OpenAI-compatible base (ending in `/v1`).
Enter the API key at the local shell prompt instead of putting it in a command,
file committed to Git, or agent prompt.

```bash
read -r -p 'Upstream OpenAI API base (ending in /v1): ' LOCAL_OPENAI_BASE_URL
export LOCAL_OPENAI_BASE_URL="${LOCAL_OPENAI_BASE_URL%/}"
read -r -s -p 'Upstream API key: ' LOCAL_OPENAI_API_KEY
printf '\n'
export LOCAL_OPENAI_API_KEY

# List the real served model IDs. Do not proceed if this request fails.
MODEL_LIST="$(curl -fsS "$LOCAL_OPENAI_BASE_URL/models" \
  -H "Authorization: Bearer $LOCAL_OPENAI_API_KEY")"
printf '%s\n' "$MODEL_LIST" |
  python -c 'import json,sys; print("\n".join(m["id"] for m in json.load(sys.stdin)["data"]))'

# Select the only model automatically, or prompt if there are multiple.
LOCAL_MODEL_ID="$(printf '%s\n' "$MODEL_LIST" | python -c 'import json,sys; ids=[m["id"] for m in json.load(sys.stdin)["data"]]; print(ids[0] if len(ids)==1 else "")')"
if [ -z "$LOCAL_MODEL_ID" ]; then
  read -r -p 'Exact served model ID from the list: ' LOCAL_MODEL_ID
fi
export LOCAL_MODEL_ID
printf 'Selected model: %s\n' "$LOCAL_MODEL_ID"
```

Use HTTPS or a private encrypted network/SSH tunnel for a remote inference
server. Plain HTTP does not encrypt your key, prompts, source code, or outputs.
Do not use a production credential in the test environment.

## 3. Option A: direct connection (preferred)

If your server implements Anthropic Messages, remove the trailing `/v1` from
the OpenAI base URL. Claude Code appends the API path itself.

```bash
export ANTHROPIC_BASE_URL="${LOCAL_OPENAI_BASE_URL%/}"
export ANTHROPIC_BASE_URL="${ANTHROPIC_BASE_URL%/v1}"
unset ANTHROPIC_API_KEY
export ANTHROPIC_AUTH_TOKEN="$LOCAL_OPENAI_API_KEY"

export ANTHROPIC_MODEL="$LOCAL_MODEL_ID"
export ANTHROPIC_DEFAULT_OPUS_MODEL="$LOCAL_MODEL_ID"
export ANTHROPIC_DEFAULT_SONNET_MODEL="$LOCAL_MODEL_ID"
export ANTHROPIC_DEFAULT_HAIKU_MODEL="$LOCAL_MODEL_ID"
export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
# Avoid inheriting a previous MAX_THINKING_TOKENS=0 override.
unset MAX_THINKING_TOKENS
```

Before launching Claude Code, test a minimal, non-streaming Anthropic Messages
request. A successful `/v1/models` response alone does not establish Messages
API compatibility.

```bash
python -c 'import json,os; print(json.dumps({"model":os.environ["LOCAL_MODEL_ID"],"max_tokens":64,"messages":[{"role":"user","content":"Say hello."}]}))' |
  curl -fsS --max-time 90 "$ANTHROPIC_BASE_URL/v1/messages" \
    -H "Authorization: Bearer $ANTHROPIC_AUTH_TOKEN" \
    -H 'anthropic-version: 2023-06-01' \
    -H 'content-type: application/json' --data-binary @-
```

A successful response should have Anthropic-style message content. If the
endpoint responds with 404/405 or otherwise only implements
`/v1/chat/completions`, use Option B. A 401/403 instead indicates an
authentication/authorization problem: verify the upstream key and model access.
If the server requires the `x-api-key` auth header rather than a bearer token,
use the appropriate Claude Code authentication variable per the server docs.

vLLM users should verify that the deployed version supports the Messages API,
and that automatic tool selection and the appropriate tool-call parser for
their exact model are enabled. Model aliases without slashes are recommended
for direct Claude Code use. See the
[vLLM Claude Code integration guide](https://docs.vllm.ai/en/stable/serving/integrations/claude_code/).

## 3. Option B: OpenAI-only server (optional LiteLLM bridge)

If the upstream only supports OpenAI Chat Completions, run an Anthropic-to-OpenAI
protocol bridge on the same machine as Claude Code. The repository contains a
credential-free template at `config/litellm.example.yaml`.

In your proxy terminal (with the upstream variables from step 2):

```bash
# Provider prefix tells LiteLLM to use the OpenAI-compatible protocol.
export LOCAL_LITELLM_MODEL="openai/$LOCAL_MODEL_ID"

# Choose a separate strong, sk- prefixed token for the loopback proxy.
read -r -s -p 'Local proxy token (sk-...): ' LITELLM_MASTER_KEY
printf '\n'
export LITELLM_MASTER_KEY

# uvx installs/runs the optional proxy without adding it to the pipeline.
uvx --from 'litellm[proxy]' litellm \
  --config config/litellm.example.yaml --host 127.0.0.1 --port 4000
```

Leave the proxy running. In each Claude Code terminal, point to the proxy
**root** (not the upstream URL and not a URL ending in `/v1`). The proxy
uses its own token, distinct from the upstream API key.

```bash
export ANTHROPIC_BASE_URL='http://127.0.0.1:4000'
unset ANTHROPIC_API_KEY
read -r -s -p 'Same local proxy token: ' ANTHROPIC_AUTH_TOKEN
printf '\n'
export ANTHROPIC_AUTH_TOKEN

export ANTHROPIC_MODEL='local-coding-model'
export ANTHROPIC_DEFAULT_OPUS_MODEL="$ANTHROPIC_MODEL"
export ANTHROPIC_DEFAULT_SONNET_MODEL="$ANTHROPIC_MODEL"
export ANTHROPIC_DEFAULT_HAIKU_MODEL="$ANTHROPIC_MODEL"
export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
# Avoid inheriting a previous MAX_THINKING_TOKENS=0 override.
unset MAX_THINKING_TOKENS
```

All three model tiers use the same local model, so background/helper model
requests also resolve to the configured gateway model. A protocol bridge
cannot make a model support tool calls if the upstream implementation does
not support them. Confirm that the server returns structured tool calls
and streaming responses before starting the pipeline.

See [Claude Code + LiteLLM](https://docs.litellm.ai/docs/proxy/client_setup/claude_code)
and [LiteLLM OpenAI-compatible providers](https://docs.litellm.ai/docs/providers/openai_compatible).

## 4. Verify Claude Code with thinking visible

Choose Option A **or** Option B, not both. From the repository root, with the selected gateway configuration exported in this terminal:

```bash
source .venv/bin/activate
printf 'Selected Claude Code model: %s\n' "$ANTHROPIC_MODEL"
claude --model "$ANTHROPIC_MODEL" --verbose --permission-mode default \
  --settings '{"alwaysThinkingEnabled":true,"showThinkingSummaries":true}'
```

Do not leave the model ID as a placeholder such as `YOUR_MODEL_ID`. For a proxy, the selected model is the proxy alias (`local-coding-model`), not the raw upstream ID.

Press **Ctrl+O** during a session to expand the transcript. `--verbose` exposes detailed activity and `showThinkingSummaries` requests visible thinking summaries. `alwaysThinkingEnabled` allows extended thinking on supported models. These settings cannot force an upstream model to expose reasoning: your local model must be reasoning-capable, and your server or gateway must translate reasoning into Anthropic `thinking` blocks / `thinking_delta` events. An OpenAI `reasoning_content` field alone is not sufficient. See the [Claude Code settings reference](https://code.claude.com/docs/en/settings-reference) and [interactive mode](https://code.claude.com/docs/en/interactive-mode).

Ask Claude Code to read `README.md` and report the first heading. Verify that it actually calls its file-reading tool and that your inference server (or proxy) records the request. If it only produces text without tool calls, resolve the model/tool-parser issue first. Keep normal Claude Code permission prompts enabled; agents execute code locally and may use Docker. Exit this verification session before running the shell commands below.

### Optional: stream the reasoning fields in a terminal

To inspect the live JSON events with a harmless prompt before running the pipeline:

```bash
claude -p --model "$ANTHROPIC_MODEL" --verbose \
  --settings '{"alwaysThinkingEnabled":true,"showThinkingSummaries":true}' \
  --output-format stream-json --include-partial-messages \
  'Explain in two sentences how a task queue works.'
```

To render just thinking and text deltas, use `jq`:

```bash
claude -p --model "$ANTHROPIC_MODEL" --verbose \
  --settings '{"alwaysThinkingEnabled":true,"showThinkingSummaries":true}' \
  --output-format stream-json --include-partial-messages \
  'Explain in two sentences how a task queue works.' |
  jq --unbuffered -jr 'select(.type == "stream_event" and .event.type == "content_block_delta") | .event.delta.thinking // .event.delta.text // empty'
```

Print mode is noninteractive and filtered output may hide tool permissions or error messages. Use the full, interactive Claude Code mode below for the actual pipeline. If the filtered output contains only normal text, inspect the unfiltered events and your inference server. See the [CLI reference](https://code.claude.com/docs/en/cli-reference).

## 5. Prepare the task queue (evaluation-only)

Exit the verification session first, and initialize the pinned Terminal-Bench 2.1 seed. This smoke test does not call the model or run Docker:

```bash
uv sync
source .venv/bin/activate
uv run python scripts/smoke_test_tbench21.py --prepare
export PIPELINE_STATE_FILE="$PWD/state/tbench21-smoke.json"
python data_pipeline.py status
```

A fresh queue should show one pending `seed_dp` task. Running `--prepare` again is idempotent; it does not reset completed or in-progress tasks. The JSON output is the Python task manager's state summary, not model output.

## 6. Run the existing agents with thinking enabled

Run one session at a time initially. For each session, start in the repository root, activate `.venv`, and ensure your gateway variables and the **same** `PIPELINE_STATE_FILE` are exported. Complete the idea stage, then the builder stage, then the review stage. Exit the finished session and check queue status before launching the next role. If `docker info` fails, resolve that before launching the builder. Press Ctrl+O in any session to inspect thinking and tool activity.

```bash
# Idea agent (generates draft specifications and tasks).
claude --model "$ANTHROPIC_MODEL" --verbose --permission-mode default \
  --settings '{"alwaysThinkingEnabled":true,"showThinkingSummaries":true}' \
  'Follow @agents/idea_agent_workspace/workflow_instructions.md. Process only pending seed tasks for an evaluation-only smoke run. Use the existing pipeline CLI and create draft specifications only; do not edit tracked pipeline source, workflow instructions, or repository configuration. If next returns no tasks, stop and report rather than claiming an in-progress task. Do not export benchmark material to training data.'

# Builder agent (builds and validates the draft tasks; Docker required).
docker info
claude --model "$ANTHROPIC_MODEL" --verbose --permission-mode default \
  --settings '{"alwaysThinkingEnabled":true,"showThinkingSummaries":true}' \
  'Follow @agents/dp_builder_workspace/workflow_instructions.md. Process only pending draft tasks for an evaluation-only smoke run. Use the existing pipeline scripts; write generated datapoint files and runtime outputs only, not tracked pipeline code or workflow instructions. If next returns no tasks, stop and report. Keep outputs local.'

# Review agent (reviews drafts and approves/rejects them).
claude --model "$ANTHROPIC_MODEL" --verbose --permission-mode default \
  --settings '{"alwaysThinkingEnabled":true,"showThinkingSummaries":true}' \
  'Follow @agents/review_agent_workspace/workflow_instructions.md. Process only pending review tasks for an evaluation-only smoke run. Review and edit generated datapoints only; use existing scripts without editing tracked source or workflow instructions. If next returns no tasks, stop and report. Keep outputs local and out of training corpora.'
```

Monitor the original task manager from another terminal (in the same repository root):

```bash
export PIPELINE_STATE_FILE="$PWD/state/tbench21-smoke.json"
uv run python data_pipeline.py status
uv run python data_pipeline.py list --type seed_dp
uv run python data_pipeline.py list --type draft_dp
uv run python data_pipeline.py list --type review_dp
```

## Optional Stage 4: test approved tasks in Harbor

After review, follow [Harbor export and independent evaluation](harbor-evaluation.md) to export the approved datapoint, verify it in new containers with nop and Oracle, and run a fresh Claude Code solving agent against a solution-free export. Do not reset the queue or publish generated artifacts.

## 7. Future sessions and rerunning a task

To return to the existing run, pull any updates, activate the virtual environment, reapply the endpoint/model variables from steps 2–3 (unless already exported), and use the existing queue:

```bash
git pull --ff-only
uv sync
source .venv/bin/activate
export PIPELINE_STATE_FILE="$PWD/state/tbench21-smoke.json"
python data_pipeline.py status
```

Use the appropriate stage command from step 6. If Claude Code stopped with a task marked `in_progress`, inspect it before restarting. Resume the Claude Code session when appropriate (the first command resumes the most recent session in this directory; use `--resume` followed by a specific session ID if multiple sessions exist), or only release the claim if the original agent is stopped and you have checked for partial work (to avoid duplicate drafts/artifacts):

```bash
claude --continue --model "$ANTHROPIC_MODEL" --verbose \
  --settings '{"alwaysThinkingEnabled":true,"showThinkingSummaries":true}'
```

```bash
python data_pipeline.py list --status in_progress
# Inspect the actual task ID shown above before releasing anything.
# python data_pipeline.py info <task-id>
# python data_pipeline.py release <task-id>
```

### Safely reset after an interrupted or unexpected agent run

If a previous agent claimed a task and stopped, `next` can return `no_tasks` even though the status shows `in_progress`. The original CLI uses a shared role-based agent ID, so seeing `seed_dp_agent` is not proof that the current session owns that claim. Do not edit the lock or task-manager source to bypass it. Normal tool permissions and prompt restrictions are not a complete sandbox; review proposed edits and commands, and reject changes to tracked pipeline source during a smoke run.

1. Stop all Claude Code sessions working on this checkout before changing the queue. Reading files (`ls`, `grep`, `cat`) does not modify them. Inspect actual tracked edits:

```bash
git status --short
git diff
git diff --cached
```

2. **Recommended clean reset:** make a separate fresh clone, leaving the old experiment intact. From the old repository root:

```bash
cd ..
CLEAN_DIR="tbench-agentic-data-pipeline-clean-$(date +%Y%m%d-%H%M%S)"
git clone https://github.com/interactivetech/tbench-agentic-data-pipeline.git "$CLEAN_DIR"
cd "$CLEAN_DIR"
uv sync
source .venv/bin/activate
uv run python scripts/smoke_test_tbench21.py --prepare
export PIPELINE_STATE_FILE="$PWD/state/tbench21-smoke.json"
python data_pipeline.py status
```

The old checkout and all its outputs are preserved. Reapply the endpoint variables if using a new terminal, then start the appropriate stage in step 6. This will create a fresh seed ID and leave one pending seed task.

3. **Alternative, update and reset the existing checkout without deleting work:** only if no agents are running. Preserve uncommitted tracked and untracked files in a local stash, and only fast-forward to the fork's latest commit:

```bash
git status --short
git stash push -u -m 'Before local agent experiment reset' && git pull --ff-only
```

If the pull fails or local commits differ from the fork, stop and use the separate clone approach above. Stashing/pulling does not reset ignored runtime state. To start a fresh queue, move the old state and generated outputs into a backup directory outside the checkout (leaving `.venv` and `.benchmark_cache` in place):

```bash
backup_dir="$(mktemp -d ../tbench-run-backup.XXXXXXXX)"
for path in state shared_workspace/data_points artifacts agents/dp_builder_workspace/artifacts agents/idea_agent_workspace/workings agents/dp_builder_workspace/drafts; do
  if [ -e "$path" ]; then
    mkdir -p "$backup_dir/$(dirname "$path")" && mv -- "$path" "$backup_dir/$path" || break
  fi
done
printf 'Previous runtime files preserved in: %s\n' "$backup_dir"
```

Check that the move succeeded before continuing. Then initialize fresh state:

```bash
uv sync
source .venv/bin/activate
uv run python scripts/smoke_test_tbench21.py --prepare
export PIPELINE_STATE_FILE="$PWD/state/tbench21-smoke.json"
python data_pipeline.py status
```

Do not use `git clean -fdx` or delete the live queue: ignored state, generated files, virtual environments and credentials could be lost. Keep the stash and backup until you have verified the new run. If you only need to resume rather than reset, retain the original queue and resume the original Claude Code session as described above.

The normal Claude Code runtime, task manager, tool scripts, Docker validation
and agent role instructions stay in place. The model serving endpoint receives
the inference requests but does not execute the pipeline's local tools.
Keep credentials in your local shell or an ignored local configuration file. Avoid asking agents to print environment variables or inspect local authentication files.
Do not commit real keys, local settings, benchmark cache, or generated
experiment outputs.

## Troubleshooting

- **`python: command not found` inside Claude Code:** exit Claude Code, activate `source .venv/bin/activate` from the repository root, and relaunch it.
- **No thinking text:** use Ctrl+O and the unfiltered streaming example above. If the API sends no Anthropic thinking blocks, verify the Qwen reasoning parser and gateway translation; changing the UI setting cannot synthesize missing reasoning.
- **Git partial clone error:** update the fork with `git pull --ff-only` and rerun the smoke test. The downloader repairs the existing cache.
- **Model not found:** check the exact served model ID (or the proxy alias).
  Avoid switching to a built-in Claude model name unless the gateway maps it.
- **404/405 for Messages:** try Option B, or enable the upstream Anthropic API.
- **Authentication errors:** check the correct token and expected auth header.
- **Tool calls or streaming fail:** confirm the model supports tools, the
  upstream server enables the appropriate parser and the API supports
  streamed tool-call responses. Start with a read-only Claude Code test.
- **Context length errors:** the workflow instructions and tools occupy
  context; use a deployed model with enough context for coding sessions.
- **Docker validation fails:** check Docker locally; inference connectivity
  does not provide a Docker daemon.
- **Privacy:** disabling nonessential Claude Code traffic reduces background
  connections, but does not guarantee that all tools are offline. Use normal
  network controls if you require that.

## Run the four-seed tmux pilot

Start with the [fresh terminal test checklist](test-tmux-pilot.md) for copy-paste commands.

Use the experiment worktree for this pilot. It has its own benchmark checkout,
queue, CSVs, and generated files. In a new worktree, set up the gateway once.

```bash
uv run python scripts/configure_gateway.py http://your-inference-host:8001/v1
```

Enter the API key at the hidden prompt. The script discovers the served model,
checks Anthropic Messages compatibility, and saves settings to
`.env.tmux-pilot` with owner-only permissions. Git ignores this file. If the
server advertises several models, rerun with `--model` and the exact ID printed
by the script. The launcher and workers read the file automatically. Do not
source it in your shell. Install tmux and start Docker before Build and Review.

```bash
uv run python scripts/tmux_pipeline.py prepare
uv run python scripts/tmux_pipeline.py start idea --workers 2
uv run python scripts/tmux_pipeline.py status

# Start each stage separately after the preceding stage has drained.
uv run python scripts/tmux_pipeline.py start build --workers 2
uv run python scripts/tmux_pipeline.py status
uv run python scripts/tmux_pipeline.py start review --workers 2
uv run python scripts/tmux_pipeline.py status
```

Preparation imports four pinned Terminal-Bench 2.1 seeds into
`state/tmux-pilot/queue.json`. Repeating preparation preserves task progress.
The pilot uses one queue per worktree. Use another experiment worktree for a
fresh run instead of mixing two runs in the same staging and review CSVs.

The launcher prints the tmux attach command. The default two workers open
side by side in the Claude Code terminal UI. Use **Ctrl+O** inside Claude
Code to expand tool activity and any thinking the gateway returned. Type
`/exit` in each worker pane once its work is done. Detach with **Ctrl+B, D**.
Add `--headless` to `start` to use live streaming JSON instead.
Worker metadata and pane transcripts are under `state/tmux-pilot/workers/`. Status includes task
counts and process exit codes. A process can exit successfully while tasks
remain, so check both before starting the next stage.

Use `uv run python scripts/tmux_pipeline.py stop` to terminate the private
pilot session. After stopping workers, `reset` archives local pilot outputs
and `prepare` creates a fresh queue. See the [stop and reset checklist](test-tmux-pilot.md#4-check-results-stop-or-reset).

If a worker exits with a claim, inspect its transcript and run
`uv run python scripts/tmux_pipeline.py recover`. This releases claims
belonging to exited workers. Start the same stage again to continue. For an
interrupted Idea worker, inspect any drafts it already created before retrying
the seed. Existing draft-to-review handoffs can be retried by draft ID.

To change the saved gateway, rerun the setup script between stages. If the
local file is absent, the launcher falls back to the exported gateway settings
and the tmux server inherits them when it starts. For that fallback, restart
the private tmux server after its workers exit if you change the exports.
Worker logs survive the server.

The worker launcher grants the repository workflow helpers used by each role
and keeps the benchmark data and outputs local for evaluation. If Claude
reports a denied tool or a gateway failure, inspect its pane log before
restarting. Do not export the pilot outputs to training data.


### Command records across Codex chats

The original manual Idea, Build, and Review commands are in
[Run the existing agents with thinking enabled](#6-run-the-existing-agents-with-thinking-enabled).
The tmux commands above are the equivalent entry points for this worktree.
Every launched worker saves its exact Claude argument list in
`state/tmux-pilot/workers/<worker>/worker.json` and its output in the adjacent
`pane.log`. The API key remains in the ignored local gateway file, outside
these command records. Use `git log --oneline main..HEAD` to see the
experiment commits from a new Codex chat.
