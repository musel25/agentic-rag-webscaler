import math
import random
from dataclasses import dataclass, field
from typing import Dict, Optional


CACHE_TARGETS = {
    "small": 0.3,
    "medium": 0.6,
    "large": 0.85,
}

# How quickly cache hit-rate approaches target per tick
CACHE_WARMUP_ALPHA = {
    "small": 0.5,
    "medium": 0.3,
    "large": 0.15,
}


@dataclass
class WebSim:
    """
    A toy discrete-time web service simulator.

    - Each tick represents ~10 seconds.
    - Uses simple queueing and cache warm-up dynamics to produce KPIs.
    """

    replicas: int = 2
    cache_size: str = "medium"  # one of: small, medium, large
    rate_limit: Optional[int] = None  # req/s cap; None means unlimited
    base_capacity_per_replica: int = 120  # req/s a single replica can serve comfortably
    seed: Optional[int] = None

    # Internal state
    queue_depth: float = 0.0  # requests
    cache_hit_rate: float = 0.5
    last_replicas: int = field(default=2, init=False)

    def __post_init__(self):
        if self.cache_size not in CACHE_TARGETS:
            raise ValueError(f"unknown cache_size: {self.cache_size}")
        if self.seed is not None:
            random.seed(self.seed)

    def _noise(self, sigma: float) -> float:
        return random.gauss(0.0, sigma)

    def step(self, rps_in: float) -> Dict[str, float]:
        """
        Advance one tick with given incoming request rate (req/s).

        Returns a dict with KPIs:
        - rps (incoming attempts)
        - p50_ms, p95_ms
        - error_rate (0..1)
        - cpu_util (0..1)
        - queue_depth (requests)
        - cache_hit_rate (0..1)
        - db_rtt_ms
        """

        # Apply rate limit (429s count as errors)
        effective_in = rps_in
        rate_limited = 0.0
        if self.rate_limit is not None:
            if effective_in > self.rate_limit:
                rate_limited = effective_in - float(self.rate_limit)
                effective_in = float(self.rate_limit)

        # Capacity this tick
        capacity = self.replicas * self.base_capacity_per_replica

        # Requests available to process = queue + incoming
        offered = self.queue_depth + effective_in
        processed = min(offered, capacity)
        # Update queue: leftover becomes new backlog
        self.queue_depth = max(offered - capacity, 0.0)

        # CPU utilization ~ processed load vs capacity (clip to 0..1)
        cpu_util = 0.0 if capacity <= 0 else max(0.0, min(processed / capacity, 1.0))

        # Cache warm-up: move current hit rate toward target
        target_hit = CACHE_TARGETS[self.cache_size]
        alpha = CACHE_WARMUP_ALPHA[self.cache_size]
        self.cache_hit_rate += alpha * (target_hit - self.cache_hit_rate)
        # small noise
        self.cache_hit_rate = max(0.0, min(self.cache_hit_rate + self._noise(0.01), 1.0))

        # DB round-trip time is lower with higher cache hit-rate
        # 5ms at perfect hit to ~45ms at 0% hit, plus tiny noise
        db_rtt_ms = 5.0 + 40.0 * (1.0 - self.cache_hit_rate)
        db_rtt_ms = max(2.0, db_rtt_ms + self._noise(0.5))

        # Service time base grows with cpu pressure (convex), plus db penalty on misses
        svc_time_ms = 20.0 + 30.0 * (cpu_util ** 2)
        miss_penalty_ms = (1.0 - self.cache_hit_rate) * 10.0  # residual DB/cache effects
        base_latency_ms = svc_time_ms + miss_penalty_ms

        # Queueing delay ~ backlog relative to capacity (seconds -> ms). Smoothed.
        queue_delay_ms = 0.0 if capacity <= 0 else 400.0 * (self.queue_depth / max(capacity, 1.0))

        # Latency percentiles
        p50_ms = max(5.0, base_latency_ms + 0.6 * queue_delay_ms + self._noise(2.0))
        p95_ms = max(p50_ms, base_latency_ms + 1.6 * queue_delay_ms + 10.0 + self._noise(5.0))

        # Error modeling
        # - 429s from rate limiting
        # - timeouts increase with queue and high p95
        timeout_err = max(0.0, 0.001 * self.queue_depth + 0.0005 * max(p95_ms - 250.0, 0.0))
        # base tiny error under load
        base_err = 0.001 + 0.01 * max(cpu_util - 0.9, 0.0)

        # Convert error contributors to rates over attempted requests
        attempted = max(rps_in, 1e-9)
        rate_limit_err_rate = rate_limited / attempted
        other_err_rate = min(0.2, base_err + timeout_err)
        error_rate = max(0.0, min(rate_limit_err_rate + other_err_rate, 1.0))

        # Return telemetry
        return {
            "rps": float(rps_in),
            "p50_ms": float(p50_ms),
            "p95_ms": float(p95_ms),
            "error_rate": float(error_rate),
            "cpu_util": float(cpu_util),
            "queue_depth": float(self.queue_depth),
            "cache_hit_rate": float(self.cache_hit_rate),
            "db_rtt_ms": float(db_rtt_ms),
            "replicas": float(self.replicas),
            "rate_limited_rps": float(rate_limited),
            "processed_rps": float(processed),
        }


def _traffic(tick: int, base: float = 220.0, amp: float = 180.0, period: int = 36) -> float:
    """Simple synthetic traffic model (req/s)."""
    # Sinusoidal pattern plus a random blip
    s = base + amp * (0.5 + 0.5 * math.sin(2 * math.pi * (tick % period) / period))
    s += random.uniform(-10.0, 10.0)
    # Occasional spike
    if tick % 50 == 0 and tick > 0:
        s += 200.0
    return max(0.0, s)


def _format_kpis(k: Dict[str, float]) -> str:
    return (
        f"rps={k['rps']:.0f} proc={k['processed_rps']:.0f} p95={k['p95_ms']:.0f}ms "
        f"err={k['error_rate']*100:.1f}% cpu={k['cpu_util']*100:.0f}% "
        f"q={k['queue_depth']:.0f} hit={k['cache_hit_rate']:.2f} db={k['db_rtt_ms']:.0f}ms "
        f"rep={int(k['replicas'])} rl_drop={k['rate_limited_rps']:.0f}"
    )


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Toy web service simulator (tick ~10s)")
    parser.add_argument("--ticks", type=int, default=120, help="number of ticks to run")
    parser.add_argument("--seed", type=int, default=42, help="random seed")
    parser.add_argument("--replicas", type=int, default=2, help="initial replicas")
    parser.add_argument("--cache", type=str, default="medium", choices=list(CACHE_TARGETS.keys()))
    parser.add_argument("--rate-limit", type=int, default=None, help="req/s cap (None for unlimited)")
    args = parser.parse_args()

    sim = WebSim(replicas=args.replicas, cache_size=args.cache, rate_limit=args.rate_limit, seed=args.seed)
    print(f"Starting sim: replicas={sim.replicas}, cache={sim.cache_size}, rate_limit={sim.rate_limit}")
    for t in range(args.ticks):
        rps_in = _traffic(t)
        kpis = sim.step(rps_in)
        print(f"t={t:03d}  {_format_kpis(kpis)}")


if __name__ == "__main__":
    main()

