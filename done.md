# Done So Far

## M0 — Simulator
- Added `sim/sim.py` implementing a discrete-time toy web service (`WebSim`).
- Models:
  - Capacity and CPU: `capacity = replicas * base_capacity_per_replica` (120 rps/replica default), CPU ≈ processed/capacity.
  - Queueing/backlog: backlog grows if offered load > capacity; contributes to latency.
  - Cache warm-up: hit-rate moves toward target per cache size with exponential smoothing; small noise.
  - DB RTT: decreases as cache hit-rate increases.
  - Latency: base service time grows with CPU pressure (convex) + queue delay; outputs `p50_ms` and `p95_ms`.
  - Errors: combination of rate-limiting drops (429) and timeout/load-driven errors.
- CLI runner inside `sim/sim.py` to simulate traffic and print KPIs per tick.

### Documentation
- Added `sim-behaviour.md` with an in-depth description of tick flow, formulas, knobs, and expected metric effects.

## How to Run
- Basic: `python3 sim/sim.py --ticks 20`
- Options:
  - `--replicas <int>`: initial replicas (default 2)
  - `--cache <small|medium|large>`: cache size (default medium)
  - `--rate-limit <int>`: req/s cap (omit for unlimited)
  - `--seed <int>`: RNG seed (default 42)
- Example: `python3 sim/sim.py --ticks 20 --replicas 2 --cache medium --seed 123`

## Sample Output (truncated)
```
Starting sim: replicas=2, cache=medium, rate_limit=None
t=000  rps=301 proc=240 p95=234ms err=6.3% cpu=100% q=61 hit=0.54 db=24ms rep=2 rl_drop=0
t=001  rps=316 proc=240 p95=429ms err=20.0% cpu=100% q=137 hit=0.55 db=23ms rep=2 rl_drop=0
...
```

## Notes & Assumptions
- One tick ≈ 10 seconds; simple sinusoidal traffic with occasional spike.
- Formulas are deliberately simple to make effects interpretable and controllable.
- Parameters (capacity per replica, warm-up speed) can be tuned as needed.

## Next Planned Work
- M1 — Implement `policy/`, `actuator/`, and `verifier/`:
  - Hard guardrails and cooldowns; snapshot/rollback; observe-and-verify.
  - Minimal driver to apply a hand-crafted intent and record verdicts in `store/`.
- Prepare `corpus/` docs and RAG stub (M2) after M1 loop is stable.

## Visualization
- Quick plot: `python3 cli/visualize.py --ticks 120 --out-png store/sim.png`
- Export data too: `python3 cli/visualize.py --ticks 120 --out-png store/sim.png --out-csv store/sim.csv`
- Options mirror the simulator knobs: `--replicas`, `--cache {small|medium|large}`, `--rate-limit`, `--seed`.
- Note: If `matplotlib` is not installed, the script will skip plotting unless `--out-csv` is provided to export raw series.
