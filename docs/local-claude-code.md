# Use Claude Code with your self-hosted model

The existing idea, builder, and review agent instructions are unchanged. Claude
Code remains the agent runtime: it reads files, runs the pipeline's Python
tools, and coordinates through the task manager. You are only replacing the
model backend, not Claude Code's tool loop.

Claude Code sends Anthropic Messages API requests. Some self-hosted servers
(including compatible versions of vLLM) implement this API in addition to their
OpenAI-compatible API. Try the direct connection first; use the optional
LiteLLM bridge only if the server does not support the Anthropic protocol.

## 1. Discover the upstream model

These examples use Bash and environment variables. Install Claude Code using
its [official instructions](https://code.claude.com/docs/en/setup), and ensure
`claude --version`, `python --version`, and `docker info` work. Docker is
needed for the builder/reviewer validation stages, not for connecting Claude Code.

Set the upstream URL to your actual OpenAI-compatible base (ending in `/v1`).
Enter the API key at the local shell prompt instead of putting it in a command,
file committed to Git, or agent prompt.

```bash
export LOCAL_OPENAI_BASE_URL='https://your-inference-host.example/v1'
read -r -s -p 'Upstream API key: ' LOCAL_OPENAI_API_KEY
printf '\n'
export LOCAL_OPENAI_API_KEY

curl -fsS "${LOCAL_OPENAI_BASE_URL%/}/models" \
  -H "Authorization: Bearer $LOCAL_OPENAI_API_KEY" |
  python -c 'import json,sys; print("\n".join(m["id"] for m in json.load(sys.stdin)["data"]))'

# Use the exact ID returned above, not an assumed model name.
export LOCAL_MODEL_ID='replace-with-model-id'
```

Use HTTPS or a private encrypted network/SSH tunnel for a remote inference
server. Plain HTTP does not encrypt your key, prompts, source code, or outputs.
Do not use a production credential in the test environment.

## 2. Option A: direct connection (preferred)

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

In your proxy terminal (with the upstream variables from step 1):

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
```

All three model tiers use the same local model, so background/helper model
requests also resolve to the configured gateway model. A protocol bridge
cannot make a model support tool calls if the upstream implementation does
not support them. Confirm that the server returns structured tool calls
and streaming responses before starting the pipeline.

See [Claude Code + LiteLLM](https://docs.litellm.ai/docs/proxy/client_setup/claude_code)
and [LiteLLM OpenAI-compatible providers](https://docs.litellm.ai/docs/providers/openai_compatible).

## 4. Verify Claude Code, then run the existing workflow

From the repository root, with either Option A or B configured:

```bash
claude --model "$ANTHROPIC_MODEL"
```

Ask Claude Code to read `README.md` and report the first heading. Verify that
it actually calls its file-reading tool and that your inference server (or
proxy) records the request. If it only produces text without tool calls,
resolve the model/tool-parser issue first. Keep normal Claude Code permission
prompts enabled; agents execute code locally and may use Docker.

For a Terminal-Bench 2.1 smoke experiment (evaluation only):

```bash
uv sync
uv run python scripts/smoke_test_tbench21.py --prepare
export PIPELINE_STATE_FILE="$PWD/state/tbench21-smoke.json"
```

Run one session at a time initially. Launch each session from the repository
root, in a terminal with the gateway variables and the same
`PIPELINE_STATE_FILE` exported:

```bash
# Idea agent (generates draft specifications and tasks).
claude --model "$ANTHROPIC_MODEL" \
  'Follow @agents/idea_agent_workspace/workflow_instructions.md. Process the available seed tasks for an evaluation-only smoke run; do not export benchmark material to training data.'

# Builder agent (builds and validates the draft tasks).
claude --model "$ANTHROPIC_MODEL" \
  'Follow @agents/dp_builder_workspace/workflow_instructions.md. Process the available draft tasks for an evaluation-only smoke run; keep outputs local.'

# Review agent (reviews drafts and approves/rejects them).
claude --model "$ANTHROPIC_MODEL" \
  'Follow @agents/review_agent_workspace/workflow_instructions.md. Process the available review tasks for an evaluation-only smoke run; keep outputs local and out of training corpora.'
```

Monitor the original task manager with:

```bash
uv run python data_pipeline.py status
```

The normal Claude Code runtime, task manager, tool scripts, Docker validation
and agent role instructions stay in place. The model serving endpoint receives
the inference requests but does not execute the pipeline's local tools.
Keep credentials in your local shell or an ignored local configuration file.
Do not commit real keys, local settings, benchmark cache, or generated
experiment outputs.

## Troubleshooting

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
