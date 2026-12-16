# 🤖 Terminal Bench Agentic Data Pipeline

**TL;DR:** I built a multi-agent system with 20+ Claude Code instances working in parallel to generate high-quality training data for terminal-based coding tasks, producing 331+ validated datapoints for my [scalable RL training project](https://github.com/Danau5tin/terminal-bench-rl).

**Why build an agentic data pipeline?**

Because generating quality training data for coding agents requires creativity, validation, and scale—tasks perfectly suited for AI collaboration.

## 🎬 See It In Action

Watch 20+ agents working in parallel to generate training data at scale:

### 20x agents in parallel
https://github.com/user-attachments/assets/6cf8819a-343a-4e03-9198-4979d4d160e5

### 6x agents in parallel (easier to follow!)

https://github.com/user-attachments/assets/450cc73b-5316-46ea-a091-278690f4689d


![Pipeline Overview](./readme_images/pipeline-overview.png)

---

## 📚 Table of Contents

- [See It In Action](#-see-it-in-action)
- [High-Level Architecture](#-high-level-architecture)
- [Pipeline Results](#-pipeline-results)
- [Agent Roles & Workflow](#-agent-roles--workflow)
  - [Idea Generation Agents](#-idea-generation-agents)
  - [Datapoint Builder Agents](#-datapoint-builder-agents)
  - [Quality Review Agents](#-quality-review-agents)
- [Task Manager System](#-task-manager-system)
- [Datapoint Structure](#-datapoint-structure)
- [Validation Pipeline](#-validation-pipeline)
- [Infrastructure & Tools](#-infrastructure--tools)
- [Getting Started](#-getting-started)
- [Key Design Decisions](#-key-design-decisions)

---

## 🏗️ High-Level Architecture

The pipeline transforms Terminal Bench evaluation tasks into diverse training datapoints through three specialized agent stages:

1. **Seed tasks** from Terminal Bench → **Idea Agents** → Creative variations
2. **Draft ideas** → **Builder Agents** → Complete executable datapoints  
3. **Built datapoints** → **Review Agents** → Production-ready training data

All agents work independently in parallel, coordinated by a central Task Manager that prevents duplication and handles failures.

---

## 📈 Pipeline Results

### Production Output
- **331 validated datapoints** generated
- **20+ agents** working concurrently
- **3 specialized agent types** with distinct roles
- **100% Docker-validated** environments

### Datapoint Categories Generated

| Category | Count | Description |
|----------|-------|-------------|
| Software Engineering | 97 | API development, CLI tools, code architecture |
| System Administration | 59 | Server config, process management, monitoring |
| Security | 42 | Vulnerability fixes, authentication, encryption |
| Data Processing | 37 | ETL pipelines, data parsing, transformations |
| Debugging | 28 | Fix race conditions, memory leaks, logic errors |
| Machine Learning | 17 | Model training, data preprocessing, evaluation |
| File Operations | 15 | File parsing, I/O optimization, format conversion |
| Scientific Computing | 15 | Numerical methods, simulations, data analysis |

### Most Common Technologies
- **Python**: Used in 196 datapoints (59%)
- **CLI Tools**: 47 datapoints
- **APIs**: 30 datapoints
- **C**: 22 datapoints

---

## 🔄 Agent Roles & Workflow

![Single DP Journey](./readme_images/single-dp-journey.png)

Each agent type operates independently with specialized tools and clear responsibilities:

### 🎨 Idea Generation Agents
- **Input**: Seed tasks from Terminal Bench
- **Process**: Analyze core skills → Generate n×multiplier variations → Select best ideas
- **Output**: Draft specifications in shared workspace

**Key Innovation**: Refinement criteria provided only AFTER brainstorming to maximize creativity

### 🔨 Datapoint Builder Agents  
- **Input**: Draft specifications from idea agents
- **Process**: Build complete scenarios → Validate via software script → Iterate until passing
- **Output**: Executable datapoints with all required components

**Validation Requirements**:
- ✅ Dockerfile builds successfully
- ✅ Tests fail before agent intervention
- ✅ All dependencies present
- ✅ Test weights sum to 1.0

### 🔍 Quality Review Agents
- **Input**: Validated datapoints from builders
- **Process**: Check quality standards → Edit if needed → Re-validate → Categorize
- **Output**: Approved datapoints with metadata or rejection with reasons

---

## 📊 Task Manager System

The Task Manager enables parallel agent coordination without complex handoffs:

```python
# Agent claims work atomically
task = tm.get_next_task("idea-agent-07", task_types=["generate_idea"])

# Process independently
draft_ideas = generate_creative_variations(task["seed_data"])

# Complete with results
tm.complete_task(task["id"], "idea-agent-07", {"drafts": draft_ideas})
```

**Features**:
- Atomic task claiming (no collisions)
- Automatic timeout recovery
- Parent-child task tracking
- Real-time status monitoring

---

## 📁 Datapoint Structure

Each training datapoint contains:

```
draft_001_a/
├── prompt.md       # 1-3 sentence task (e.g., "Auth times out with 100+ users. Fix it.")
├── dockerfile      # Ubuntu 24.04 (or similar) environment setup
├── tests.py        # Pytest verification functions
├── weights.json    # Test importance distribution
└── files/          # Additional resources
    ├── app.py      # Broken code to fix
    └── config.json # Configuration files
```

---

## ✅ Validation Pipeline

Shared validation tools ensure quality across all agents:

1. **Docker Build**: Environment must build successfully
2. **Test Discovery**: Pytest must find all test functions
3. **Fail-First**: Tests must fail in initial state
4. **Dependency Check**: All required packages present
5. **Weight Validation**: Test weights sum to exactly 1.0

---

## 🛠️ Infrastructure & Tools

### Workspace Organization
```
agents/
├── idea_agent_workspace/      # Idea generation tools & instructions
├── dp_builder_workspace/      # Building tools & staging areas
└── review_agent_workspace/    # Review tools & quality checks

shared_workspace/              # Common filesystem for all agents
shared_tools/                  # Validation, patching, utilities
task_manager/                  # Coordination & state management
```

### Agent-Specific Tools
- **Idea Agents**: `get_task_parameters.py`, `get_idea_refinement_details.py`
- **Builder Agents**: `create_dp.py`, `add_dp_to_review.py`
- **Review Agents**: `approve_datapoint.py`, `cancel_datapoint.py`, `show_categories_tags.py`

### Shared Tools
- `validate_datapoint.py` - Complete validation suite
- `patch_dp.py` - Update datapoint components
- `patch_additional_files.py` - Manage resource files

---

## 🚀 Getting Started

This fork supports legacy Terminal-Bench tasks and Harbor-format Terminal-Bench 2.x tasks, including 2.1.

Requirements: Python 3.11+ and Git on Linux/macOS (or WSL). Docker is required only for building and validating datapoint environments, and Claude Code or another coding agent is needed for real generation runs. The pipeline scripts use Python's standard library.

```bash
git clone https://github.com/interactivetech/tbench-agentic-data-pipeline.git
cd tbench-agentic-data-pipeline
uv sync
uv run python -m unittest discover -s tests -v
```

### Pull and test Terminal-Bench 2.1: multi-source-data-merger

```bash
# The smoke test fetches one task from a pinned upstream revision.
uv run python scripts/smoke_test_tbench21.py

# Also prepare a persistent, separate seed queue for manual experimentation.
uv run python scripts/smoke_test_tbench21.py --prepare
export PIPELINE_STATE_FILE=state/tbench21-smoke.json
uv run python data_pipeline.py status
```

The pull is a sparse checkout of the instruction, task.toml, environment (including the real JSON, CSV and Parquet input files), and verifier files. It does not check out the solution. The upstream revision is pinned by the script, and the local cache is gitignored. The smoke test uses a temporary state file to verify the importer, idempotency, exclusive claims, parent-child task creation, completion and release. It simulates queue handoffs; it does **not** call an AI agent or execute the original benchmark.

For an existing local checkout, run:

```bash
uv run python scripts/smoke_test_tbench21.py --task-dir /path/to/tasks/multi-source-data-merger
```

Optional Docker environment build (Docker daemon required):

```bash
docker build -t tbench21-merger-smoke .benchmark_cache/terminal-bench-2-1-12b7565679ce/tasks/multi-source-data-merger/environment
```

The original benchmark is evaluation-only. Keep the imported task, any benchmark-derived outputs and notices out of training corpora. Do not commit the cached inputs or runtime CSV changes. The smoke run intentionally leaves the historical tracked CSV files untouched.

### Import your own seeds

```bash
# Import all tasks in a directory, or pass a single task directory.
uv run python init_seed_tasks.py /path/to/tasks
# Import only one task from a directory:
uv run python init_seed_tasks.py /path/to/tasks --task multi-source-data-merger
```

Legacy imports accept task.yaml, Dockerfile and tests/. Harbor imports accept instruction.md, task.toml, environment/Dockerfile (or a configured Docker image), and tests/. The existing task_yaml, dockerfile and test_files keys remain available to agents; Harbor adds instruction, task_toml, docker_image, and an environment file manifest. Binary fixtures remain in the source checkout instead of being embedded in JSON. The importer preserves benchmark notices and skips already-imported task names of the same format. Run initialisation before launching workers.

### Use Claude Code with a self-hosted model

Keep Claude Code as the agent runtime and configure the model gateway locally.
If your server exposes the Anthropic Messages API, connect directly; otherwise
use the optional LiteLLM protocol bridge. No custom agent runner is required,
and no personal URL, key, or model identifier is committed.

See [local Claude Code configuration and thinking-enabled runbook](docs/local-claude-code.md) for installation, direct or OpenAI-compatible gateway setup, model discovery, virtual-environment activation, smoke-test preparation, role commands, live reasoning display, safe reset after an interrupted agent, and repeat runs.

### Launch the agent workflows manually

For independent, non-benchmark training seeds, initialise a fresh queue (unset PIPELINE_STATE_FILE to use the default). From the repository root, launch individual coding-agent sessions with the following instructions. For an evaluation-only experiment, keep the separate smoke queue and explicitly instruct each agent not to export benchmark material to training data.

- Idea agent: See @agents/idea_agent_workspace/workflow_instructions.md.
- Builder agent: See @agents/dp_builder_workspace/workflow_instructions.md.
- Review agent: See @agents/review_agent_workspace/workflow_instructions.md.

The reviewer now defaults to a repository-local, ignored state/reviewed_experiment.csv. The builder and reviewer use fresh, ignored CSVs in state/staging and state/review. The old checked-in staging and review CSV snapshots are preserved but no longer used by default. For a separate experiment, use a fresh clone. Full agent generation and Docker validation require a local agent/Docker setup.

---

## 💡 Key Design Decisions

### Why Multiple Agent Types?
- **Separation of concerns**: Each agent excels at one task
- **Parallel scaling**: Multiple instances per type
- **Quality gates**: Three-stage validation ensures high standards

### Why Shared Filesystem?
- **Simplicity**: No complex message passing
- **Reliability**: File operations are atomic
- **Debugging**: Easy to inspect intermediate states

### Why Task Manager?
- **Coordination**: Prevents duplicate work
- **Recovery**: Handles agent failures gracefully
- **Monitoring**: Real-time pipeline visibility

---

**Built with Claude Code** 🤖 - This entire multi-agent system was developed using Claude Code, demonstrating the power of AI agents building infrastructure for other AI agents.

## Stage 4: Native Harbor export and independent evaluation (local only)

After a successful review, export an approved datapoint to the Terminal-Bench 2.1-style Harbor task format. The optional private Oracle is explicitly supplied and is never copied into the Docker build context. Run independent nop (reward 0) and Oracle (reward 1) baselines before evaluating with Claude Code. The original three agent workflows remain unchanged.

See [Harbor export and evaluation](docs/harbor-evaluation.md) for the pinned Harbor installation, independent smoke test, export, Oracle packaging, baseline validation, and local-model solving commands. All generated outputs and trial logs stay under ignored local paths.

See the [December 16, 2026 local-Qwen end-to-end experiment report](docs/experiments/2026-12-16-local-qwen-harbor-smoke.md) for the successful live generation, nop/Oracle baselines, and independent Claude Code solving trial.
