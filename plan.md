# Implementation Plan — Agentic Web Service Autoscaler

## Objectives
- SLO adherence: keep `p95_ms <= 200` and `error_rate <= 1%`.
- Cost awareness: prefer minimal safe changes (replicas/cache/rate-limit).
- Explainability: every action includes rationale and citations to corpus docs.
- Safety: hard policy gate, observe-and-verify, and automatic rollback.
- Reproducibility: deterministic runs via seeds; structured logs in `store/`.

## Architecture
- `sim/`: discrete-time simulator producing KPIs and honoring control knobs.
- `brain/`: builds LLM prompt context with RAG; proposes Intent JSON.
- `policy/`: validates intents against guardrails and cadence.
- `actuator/`: applies changes to the simulator and returns a rollback snapshot.
- `verifier/`: observes KPIs post-change and triggers rollback if needed.
- `store/`: structured records of ticks, intents, decisions, and verdicts.
- `corpus/`: tiny knowledge base used for grounding and rationale.
- `cli/runner.py`: orchestration loop for experiments and scenarios.

## Data & Schemas
- Intent JSON (LLM output → policy):
  {
    "change_id": "chg-YYYY-MM-DD-n",
    "targets": ["toy-web-svc"],
    "proposals": [
      {"op":"scale_up", "replicas":"+1"},
      {"op":"set_cache_size", "value":"large"}
    ],
    "rationale": "...cites corpus files...",
    "expected_effects": {"p95_ms":"<=200","error_rate":"<=1%"},
    "safeguards": {"rollback_if":{"p95_ms":">240","error_rate":">=2%"},"observe_s":600}
  }
- KPI tick record: summary of metrics returned by `WebSim.step()` plus tick index.
- Verdict record: before/after KPI deltas, pass/fail, rollback performed.
- Snapshot: simulator knobs prior to actuation for rollback.

## Milestones & Tasks

M0 — Simulator (foundations)
- Implement `sim/sim.py` with `WebSim`:
  - Inputs: `replicas`, `cache_size`, `rate_limit`, `seed`, `rps_in`.
  - Dynamics: capacity, queue/backlog, cache warm-up, db RTT, simple errors.
  - Outputs: `rps`, `p50_ms`, `p95_ms`, `error_rate`, `cpu_util`, `queue_depth`, `cache_hit_rate`, `db_rtt_ms`.
- CLI: run N ticks with a basic traffic model; print KPIs.
- Deliverables: script + README notes in `done.md` and `sim-behaviour.md` explaining dynamics and KPIs.

M1 — Policy Gate, Actuator, Verifier (no LLM)
- Policy:
  - Validate schema and ops; enforce bounds (e.g., `replicas <= 5`).
  - Rate limit changes (cooldowns); only one change/5 min; cache changes /30 min.
- Actuator:
  - Apply ops: `scale_up/down`, `set_cache_size`, `set_rate_limit`.
  - Return snapshot for rollback.
- Verifier:
  - Observe KPIs for `observe_s` window; evaluate rollback conditions.
  - Execute rollback and record verdict if violated.
- Minimal driver:
  - Hand-crafted intent to validate policy→actuator→verifier loop.
  - Save series and verdicts into `store/` (JSONL/CSV).

M2 — RAG Stub
- `corpus/` docs: `policy.md`, `runbook-latency.md`, `platform-limits.md`, `incidents.md`.
- Retriever: simple keyword or TF-IDF over small corpus; return top-2 snippets.
- “LLM” stub: small rule engine mapping KPI patterns to a valid Intent JSON and rationale citing retrieved snippets.
- Orchestration: on decision ticks, call stub → policy → actuator → verifier.

M3 — Real LLM Integration
- Prompting:
  - System prompt with role, constraints, and output-format instruction.
  - User prompt with SLOs, current 10-min KPI summary, prior actions.
  - Inject retrieved snippets as additional context.
- Call local model (e.g., Ollama) with retries; JSON-parse and validate intent.
- Safety leash: the LLM only proposes; policy gate and verifier remain authoritative.

M4 — Experiments & Safety
- Scenarios:
  - Scale-up: `p95↑ + CPU↑` → `scale_up`.
  - DB bottleneck: `p95↑ + CPU↓ + db_rtt↑` → cache bump better than scale.
  - Thundering herd: spike → temporary `rate_limit`.
  - Regression: induced bad change → rollback triggers.
- Metrics:
  - SLO attainment time; average replicas (cost); change efficiency; rollback rate.
- Baseline comparison: static CPU-threshold autoscaler.
- Artifacts: logs in `store/`; short write-up in `done.md`.

## CLI Workflows
- Simulator only (M0): `python3 sim/sim.py --ticks 120`.
- Policy loop with manual intent (M1): `python3 cli/runner.py --scenario manual-intent.json`.
- Agentic loop with RAG stub (M2): `python3 cli/runner.py --agent stub`.
- Agentic loop with LLM (M3): `python3 cli/runner.py --agent llm --model <name>`.
 - Visualization: `python3 cli/visualize.py --ticks 120 --out-png store/sim.png [--out-csv store/sim.csv]`.

## Testing & Validation
- Unit tests: policy bounds/cooldowns; actuator apply/rollback; simulator invariants.
- Integration: end-to-end run over a short scenario; verify JSON logs and rollback behavior.
- Determinism checks with fixed seeds for reproducible comparisons.

## Repository Layout (target)
.
├── sim/
│   └── sim.py
├── policy/
│   ├── policy.py
│   └── __init__.py
├── actuator/
│   ├── actuator.py
│   └── __init__.py
├── verifier/
│   ├── verifier.py
│   └── __init__.py
├── brain/
│   ├── rag.py
│   ├── prompts.py
│   ├── llm.py
│   └── __init__.py
├── corpus/
│   ├── policy.md
│   ├── runbook-latency.md
│   ├── platform-limits.md
│   └── incidents.md
├── cli/
│   └── runner.py
├── store/
│   └── (logs and outputs)
├── plan.md
└── done.md

## Risks & Mitigations
- Overfitting toy formulas: keep parameters configurable; validate via scenarios.
- LLM JSON validity: strict schema validation and retry prompting.
- Non-determinism: seed RNG; isolate stochasticity to traffic and measurement noise.
- Scope creep: deliver M0→M1→M2 sequentially; LLM integration only after stub is stable.

## Definition of Done
- All milestones complete with runnable demos, logs, and short notes in `done.md`.
- Baseline vs agentic comparison recorded with metrics.
- Clear instructions to reproduce experiments.
