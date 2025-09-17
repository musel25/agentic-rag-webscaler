# Simulation Behaviour — WebSim

This document explains the discrete-time simulator in `sim/sim.py` in detail: its knobs, internal state, per‑tick flow, formulas, outputs, and how changes (scale, cache, rate‑limit) affect KPIs.

## Overview
- Time model: one tick ≈ 10 seconds.
- Purpose: produce interpretable KPIs for a toy web service under load, with dynamics shaped by capacity, backlog, cache warm‑up, and DB latency.
- Determinism: providing `--seed` fixes stochastic elements (traffic noise and measurement noise), enabling reproducible runs.

## Inputs (Knobs)
- `replicas` (int, default 2): number of service replicas. Capacity scales linearly.
- `cache_size` (str: `small|medium|large`, default `medium`): sets cache hit‑rate target and warm‑up speed.
  - Targets: `small=0.30`, `medium=0.60`, `large=0.85`.
  - Warm‑up alphas (per tick): `small=0.50`, `medium=0.30`, `large=0.15`.
- `rate_limit` (int|None): hard cap on admitted req/s; overflow becomes 429 errors and does not enter the queue.
- `base_capacity_per_replica` (int, default 120): comfortable req/s each replica can serve.
- `seed` (int|None): seeds RNG for traffic noise and internal measurement noise.

## Internal State
- `queue_depth` (float, requests): backlog carried across ticks.
- `cache_hit_rate` (float, 0..1): evolves toward target based on `cache_size`.
- `last_replicas` (int): reserved for future dynamics; not currently used.

## Outputs (KPIs)
Each `step()` returns a dict with:
- `rps`: attempted incoming requests (pre rate‑limit).
- `processed_rps`: requests actually processed this tick.
- `rate_limited_rps`: requests rejected by rate‑limit (count as errors).
- `p50_ms`, `p95_ms`: latency percentiles.
- `error_rate`: fraction of attempted requests failing (includes rate‑limit + timeouts/load errors).
- `cpu_util`: processed load vs capacity (0..1).
- `queue_depth`: end‑of‑tick backlog in requests.
- `cache_hit_rate`: current hit‑rate.
- `db_rtt_ms`: DB round‑trip estimate influenced by cache efficacy.
- `replicas`: current replica count (echo of knob).

## Per‑Tick Flow
Given incoming rate `rps_in`:
1) Rate‑limit
   - `effective_in = min(rps_in, rate_limit)` if set; `rate_limited = rps_in - effective_in`.
2) Capacity
   - `capacity = replicas * base_capacity_per_replica`.
3) Process vs Queue
   - `offered = queue_depth + effective_in`.
   - `processed = min(offered, capacity)`.
   - `queue_depth = max(offered - capacity, 0)` (carry backlog to next tick).
4) CPU Utilization
   - `cpu_util = clamp(processed / capacity, 0..1)` (0 if capacity ≤ 0).
5) Cache Warm‑up
   - Move toward size‑specific target: `cache_hit_rate += alpha * (target - cache_hit_rate)`.
   - Add small Gaussian noise (σ≈0.01) and clamp to 0..1.
6) DB Latency
   - `db_rtt_ms = 5 + 40*(1 - cache_hit_rate) + noise(σ≈0.5)`; floor at 2ms.
7) Base Service Time
   - `svc_time_ms = 20 + 30 * (cpu_util^2)` (convex CPU pressure effect).
   - `miss_penalty_ms = 10 * (1 - cache_hit_rate)`.
   - `base_latency_ms = svc_time_ms + miss_penalty_ms`.
8) Queueing Delay
   - `queue_delay_ms = 400 * (queue_depth / max(capacity,1))` (0 if capacity ≤ 0).
9) Latency Percentiles
   - `p50_ms = max(5, base_latency_ms + 0.6*queue_delay_ms + noise(σ≈2))`.
   - `p95_ms = max(p50_ms, base_latency_ms + 1.6*queue_delay_ms + 10 + noise(σ≈5))`.
10) Errors
   - Rate‑limit errors: `rate_limit_err_rate = rate_limited / max(rps_in,ε)`.
   - Timeout/load errors: `timeout_err = 0.001*queue_depth + 0.0005*max(p95_ms - 250, 0)`.
   - Base under‑load error: `base_err = 0.001 + 0.01*max(cpu_util - 0.9, 0)`.
   - `other_err_rate = min(0.2, base_err + timeout_err)`; total `error_rate = clamp(rate_limit_err_rate + other_err_rate, 0..1)`.

## Traffic Model (`_traffic`)
- `base=220`, `amp=180`, `period=36` ticks → smooth sinusoid.
- Adds uniform noise ±10 rps.
- Every 50 ticks (t % 50 == 0, t>0): injects a +200 rps spike.

## How Knobs Affect KPIs
- Scale (`replicas`):
  - Increases `capacity` → lowers `cpu_util` and `queue_depth`.
  - Reduces `queue_delay_ms` and typically lowers `p95_ms` and `error_rate`.
  - Diminishing returns if bottleneck shifts to cache/DB (high `db_rtt_ms`).
- Cache (`cache_size`):
  - Higher target hit‑rate with slower warm‑up for larger caches.
  - As `cache_hit_rate` rises: `db_rtt_ms` drops; `miss_penalty_ms` falls → latency improves.
  - Indirectly lowers `timeout_err` via lower `p95_ms`.
- Rate‑limit (`rate_limit`):
  - Caps `effective_in`; excess is counted in `rate_limited_rps` and contributes to `error_rate`.
  - Helps control `queue_depth` and `p95_ms` during spikes; trades availability for latency/SLO.

## Typical Patterns
- Sustained overload (offered > capacity):
  - `queue_depth` grows; `p95_ms` rises super‑linearly due to queueing; `error_rate` rises from timeouts even without rate‑limit.
- Cold cache after upsizing cache:
  - `cache_hit_rate` initially dips toward new target then warms gradually (per alpha); expect temporary higher `db_rtt_ms` and latency until warmed.
- Thundering herd (traffic spike):
  - Short‑term `queue_depth` surge; `p95_ms` spike; rate‑limit can bound tail latency at the cost of higher `error_rate` from 429s.

## Units and Ranges
- Rates: `rps`, `processed_rps`, `rate_limited_rps` in requests/second.
- Latency: `p50_ms`, `p95_ms`, `db_rtt_ms` in milliseconds.
- Fractions: `cpu_util` (0..1), `cache_hit_rate` (0..1), `error_rate` (0..1).
- Queue: `queue_depth` in requests (not seconds).

## Simplifications & Limitations
- Single queue and homogeneous replicas; no per‑replica variance.
- No explicit GC pauses, network jitter, or tail amplification sources beyond queueing.
- Cache model is first‑order and global; no working‑set size or key churn modeling.
- `base_capacity_per_replica` is fixed; real systems vary with input mix and cache/DB health.

## CLI Notes
- Run: `python3 sim/sim.py --ticks 120 --replicas 2 --cache medium --seed 42`.
- Output line per tick (example fields): `rps=... proc=... p95=...ms err=... cpu=...% q=... hit=... db=...ms rep=... rl_drop=...`.

## Extension Points
- Add burstiness to traffic, multi‑tier caches, or non‑linear capacity vs replicas.
- Model autoscaling delays (spin‑up lag) by staging `replicas` changes over several ticks.
- Introduce per‑replica variance or partial outages for resilience scenarios.

