# Experiment report: local Qwen → agentic task generation → Harbor evaluation

**Date:** 2026-12-16  
**Status:** successful end-to-end proof of concept (one independently evaluated generated task)  
**Repository:** `interactivetech/tbench-agentic-data-pipeline`  
**Scope:** local, evaluation-only experiment; no benchmark-derived training data or published task artifacts.

## Executive summary

The fork successfully imported a single pinned Terminal-Bench 2.1 seed, ran the existing Idea, DP Builder and Review workflows using Claude Code against a self-hosted Qwen endpoint, exported a reviewed synthetic debugging task to Harbor, and evaluated that task in isolated Docker trials. The no-op baseline received reward 0, the private Oracle received reward 1, and a fresh Claude Code solving agent using the same local model alias received reward 1 with zero execution exceptions.

This establishes feasibility of the complete workflow for this one task. It does **not** establish a general benchmark pass rate or independence from the model used to generate the task.

## Configuration

| Component | Observed configuration |
|---|---|
| Seed benchmark | Terminal-Bench 2.1, `multi-source-data-merger` |
| Pinned upstream revision | `12b7565679ce5006230b820666353673a133db93` |
| Agent runtime | Claude Code; host reported v2.1.350 during review setup |
| Inference | Self-hosted Qwen, served model alias `qwen4`, Anthropic Messages-compatible endpoint |
| Orchestration | Existing Python file-backed task manager; agents launched sequentially |
| Benchmark runtime | Harbor 0.28.0, local Docker |
| Solving trial | One sample, one concurrent trial, solution-free task export, binary grading |
| Fork revision used for Harbor evaluation | `9821892d857506ddf30adb7e0df3de88362fa32b` |
| Runtime isolation | Separate Docker trials; reference solution explicitly packaged outside the initial build context |
| Solver setup allowance | 18 minutes (360-second default × 3); task solving allowance 30 minutes |

The exact Qwen checkpoint/weights, serving parameters, hardware, container Claude Code version and token counts were not captured in the supplied console summaries. The endpoint address and authentication token are deliberately omitted.

## Generation pipeline

The seed provided a multi-source data integration capability. The Idea Agent reported brainstorming 20 ideas and refining five into draft specifications across distinct domains and difficulty levels. One draft was built and reviewed in this experiment.

| Stage | Outcome | Observed elapsed time |
|---|---|---:|
| Seed import / queue preparation | One pending seed; pinned Harbor layout and local queue lifecycle smoke checks passed | Not recorded |
| Idea Agent | One seed completed, five drafts created | Not measured |
| DP Builder Agent | First draft built; Docker validation passed; reference fix retained privately | Approximately 48 min |
| Review Agent | First draft approved without edits | 5 min 11 sec |
| Harbor exporter | Approved CSV converted to native task directory; separate private Oracle export | Not measured |

The approved task (`draft_dp_37b09e60`) is a **hard Go-based retail inventory reconciliation debugging task**, with heterogeneous SQLite, CSV and XML inputs, a written data contract and three deterministic verification tests. It is a new task inspired by the seed's general integration capability, not an official Terminal-Bench 2.1 task or an exact copy of the seed.

The builder reported that all tests failed on the initial implementation and passed with the corrected reference. The reviewer approved without edits, relying on builder validation. Subsequent Harbor baselines independently exercised both initial and corrected states. The reference packaging agent reported preserving the original verified source fix and a script that applies it in a fresh container; no reference code or answer fixtures are included in this report.

The final generation queue reported seven tasks:

| Type | Completed | Pending |
|---|---:|---:|
| Seed | 1 | 0 |
| Draft | 1 | 4 |
| Review | 1 | 0 |

No tasks were in progress, failed or cancelled. The four remaining drafts were intentionally left pending while the first task's full lifecycle was validated.

## Harbor validation and independent solving

Before exporting the generated task, the new Stage 4 smoke test passed both baselines on a tiny, unrelated synthetic fixture. This confirmed the export, Docker, verifier and reward-reading integration independently of the generated task.

| Task | Agent | Expected reward | Observed reward | Exceptions | Harbor job runtime |
|---|---|---:|---:|---:|---:|
| Infrastructure smoke | nop | 0 | 0 | 0 | 29 sec |
| Infrastructure smoke | Oracle | 1 | 1 | 0 | 20 sec |
| Generated inventory task | nop | 0 | 0 | 0 | 21 sec |
| Generated inventory task | Oracle | 1 | 1 | 0 | 29 sec |
| Generated inventory task | Claude Code / qwen4 | Not predetermined | **1** | **0** | **15 min 15 sec** |

The successful solver trial used the solution-free export. The job reported one completed trial, mean reward 1.000 and zero exceptions. The binary verifier awards 1 only when the complete weighted test suite passes. The elapsed shell time was 15 min 21.003 sec.

The successful job's progress display indicated approximately 8 min 45 sec before the agent began solving, approximately 6 min 14 sec between the start of solving and the next phase, and about 16 seconds to finish verification and cleanup. These are estimates from the console progress timestamps, not precise per-phase timings or API durations. The total job runtime includes setup, solving and verification. The builder plus review took approximately 53 min 11 sec, excluding Idea Agent time and separate Oracle packaging.

### Setup-timeout failure and resolution

The first real-agent Harbor attempt terminated with `AgentSetupTimeoutError` after a 6 min 21 sec job runtime. It had zero completed trials, one exception and no valid solving reward. It must not be counted as a model failure or score of zero.

Harbor installs an agent inside each task environment, even when Claude Code is already available on the host. The default setup timeout at Harbor 0.28.0 is 360 seconds. A retry with `--agent-setup-timeout-multiplier 3` (18-minute setup allowance) and debug logging completed installation, model execution and verification successfully. The solving timeout itself was unchanged. No benchmark content or verifier changes were needed for this retry. The exact cause of the slow installation was not determined.

An earlier local configuration issue was resolved by restoring the self-hosted endpoint variables in the launching shell. Experiment files were also found in the separate clean checkout rather than the original interrupted checkout. A single checkout and consistent queue path are important for reproduction; do not reset completed state when troubleshooting.

## Reproduction

Follow [local Claude Code configuration](../local-claude-code.md) and the [Harbor evaluation runbook](../harbor-evaluation.md) in the checkout containing the approved experiment. Install Harbor 0.28.0, prepare the seed, process each agent role, export the approved CSV row, package the private reference and validate nop and Oracle. Use only the solution-free export for the real solver.

The successful solver invocation (requires the local environment variables to be configured first):

```bash
export TASK_ID=draft_dp_37b09e60

time harbor run \
  -p "artifacts/harbor/$TASK_ID" \
  -a claude-code \
  -m "$ANTHROPIC_MODEL" \
  --skip-model-parsing-and-provider-mapping \
  --base-url "$ANTHROPIC_BASE_URL" \
  --api-key-name ANTHROPIC_AUTH_TOKEN \
  --agent-setup-timeout-multiplier 3 \
  --debug \
  -k 1 -n 1 \
  --jobs-dir artifacts/harbor-jobs
```

Keep the actual approved CSV, reference files, task directories, transcripts and job outputs local. They are not included in this repository report. Fresh generation may produce different drafts; the task ID above refers specifically to the observed run.

## Evidence and limitations

- Evidence is the user's local terminal outputs and agent summaries from the experiment; the local raw task files and trial logs were not independently transferred or inspected for this report. Observed Harbor rewards and exceptions are distinguished from agent-reported generation details.
- Repository-side development passed 13 unit tests and a synthetic export preparation test; the user's separate live Docker smoke then passed both baselines.
- One successful solving trial on one selected task is a proof of concept, not a statistically meaningful success-rate estimate. The same model alias participated in generation and solving, and there is no cross-model or human baseline.
- The negative/positive baselines show the verifier distinguishes this initial environment from this reference solution. They do not prove exhaustive test coverage, resistance to verifier gaming, or task novelty.
- Exact inference/token metrics and full end-to-end generation runtime are not available. Reported setup and solve phase durations are approximate.
- Model checkpoints, serving settings, hardware, image digests and the in-container Claude Code version should be recorded in future runs for stronger reproducibility.

## Recommended follow-up

1. Process the remaining four drafts, export and independently validate each approved task.
2. Run repeated solving trials with at least one different model/checkpoint to assess difficulty, variance and potential model-specific generation bias.
3. Record per-stage wall time, agent setup/solve time, token counts where reliable, validation attempts, and separate infrastructure exceptions from valid rewards.
4. Consider a version-pinned, preinstalled Claude Code evaluation image to reduce setup overhead while preserving a consistent initial task environment.

Keep this experiment and its derivatives strictly for evaluation. No raw benchmark content, generated task artifacts, reference solution or credentials are committed in this report.
