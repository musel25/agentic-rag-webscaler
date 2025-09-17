import argparse
import os
from typing import List, Dict


def ensure_dir(path: str) -> None:
    d = os.path.dirname(path)
    if d and not os.path.exists(d):
        os.makedirs(d, exist_ok=True)


def run_sim(ticks: int, replicas: int, cache: str, rate_limit: int | None, seed: int) -> List[Dict[str, float]]:
    # Import here to keep script lightweight; fall back to path-based import if package import fails
    try:
        from sim import sim as simmod  # type: ignore
    except Exception:
        import importlib.util
        import pathlib
        import sys
        sim_file = pathlib.Path(__file__).resolve().parents[1] / "sim" / "sim.py"
        spec = importlib.util.spec_from_file_location("simmod", sim_file)
        assert spec and spec.loader
        simmod = importlib.util.module_from_spec(spec)  # type: ignore
        sys.modules["simmod"] = simmod  # type: ignore
        spec.loader.exec_module(simmod)  # type: ignore

    sim = simmod.WebSim(replicas=replicas, cache_size=cache, rate_limit=rate_limit, seed=seed)
    rows: List[Dict[str, float]] = []
    for t in range(ticks):
        rps_in = simmod._traffic(t)  # re-use the module's traffic generator
        kpis = sim.step(rps_in)
        kpis["t"] = t
        rows.append(kpis)
    return rows


def save_csv(rows: List[Dict[str, float]], path: str) -> None:
    import csv

    ensure_dir(path)
    if not rows:
        with open(path, "w", newline="") as f:
            f.write("")
        return
    fields = ["t"] + [k for k in rows[0].keys() if k != "t"]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def plot(rows: List[Dict[str, float]], path: str) -> None:
    try:
        import matplotlib.pyplot as plt
    except Exception as e:
        raise RuntimeError(
            "matplotlib is required to plot. Install it or use --out-csv to export data."
        ) from e

    ensure_dir(path)
    t = [r["t"] for r in rows]

    def series(key: str) -> List[float]:
        return [float(r[key]) for r in rows]

    rps = series("rps")
    proc = series("processed_rps")
    rl = series("rate_limited_rps")
    p50 = series("p50_ms")
    p95 = series("p95_ms")
    err = [100.0 * v for v in series("error_rate")]
    cpu = [100.0 * v for v in series("cpu_util")]
    q = series("queue_depth")
    hit = [100.0 * v for v in series("cache_hit_rate")]
    db = series("db_rtt_ms")
    reps = series("replicas")

    fig, axes = plt.subplots(3, 2, figsize=(12, 8), constrained_layout=True)
    ax = axes[0][0]
    ax.plot(t, rps, label="rps", color="#1f77b4")
    ax.plot(t, proc, label="processed_rps", color="#2ca02c")
    ax.plot(t, rl, label="rate_limited_rps", color="#d62728")
    ax.set_title("Load & Processing")
    ax.set_ylabel("req/s")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="upper right")

    ax = axes[0][1]
    ax.plot(t, p50, label="p50_ms", color="#8c564b")
    ax.plot(t, p95, label="p95_ms", color="#ff7f0e")
    ax.set_title("Latency")
    ax.set_ylabel("ms")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="upper right")

    ax = axes[1][0]
    ax.plot(t, err, label="error_rate %", color="#d62728")
    ax.set_title("Errors")
    ax.set_ylabel("% of requests")
    ax.grid(True, alpha=0.3)

    ax = axes[1][1]
    ax.plot(t, cpu, label="cpu_util %", color="#9467bd")
    ax2 = ax.twinx()
    ax2.plot(t, reps, label="replicas", color="#17becf", linestyle=":")
    ax.set_title("CPU & Replicas")
    ax.set_ylabel("CPU %")
    ax2.set_ylabel("replicas")
    ax.grid(True, alpha=0.3)
    # handle legends for twin axis
    lines, labels = ax.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(lines + lines2, labels + labels2, loc="upper right")

    ax = axes[2][0]
    ax.plot(t, q, label="queue_depth", color="#7f7f7f")
    ax.set_title("Queue Depth")
    ax.set_ylabel("requests")
    ax.grid(True, alpha=0.3)

    ax = axes[2][1]
    ax.plot(t, hit, label="cache_hit %", color="#2ca02c")
    ax2 = ax.twinx()
    ax2.plot(t, db, label="db_rtt_ms", color="#1f77b4")
    ax.set_title("Cache & DB")
    ax.set_ylabel("cache %")
    ax2.set_ylabel("ms")
    ax.grid(True, alpha=0.3)
    lines, labels = ax.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(lines + lines2, labels + labels2, loc="upper right")

    fig.suptitle("WebSim — KPIs over time", fontsize=14)
    plt.savefig(path, dpi=150)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run WebSim and visualize KPIs")
    parser.add_argument("--ticks", type=int, default=120, help="number of ticks to run")
    parser.add_argument("--seed", type=int, default=42, help="random seed")
    parser.add_argument("--replicas", type=int, default=2, help="initial replicas")
    parser.add_argument("--cache", type=str, default="medium", choices=["small", "medium", "large"], help="cache size")
    parser.add_argument("--rate-limit", type=int, default=None, help="req/s cap (None for unlimited)")
    parser.add_argument("--out-png", type=str, default="store/sim.png", help="output PNG path for plots")
    parser.add_argument("--out-csv", type=str, default=None, help="optional CSV path to export raw series")
    args = parser.parse_args()

    rows = run_sim(
        ticks=args.ticks,
        replicas=args.replicas,
        cache=args.cache,
        rate_limit=args.rate_limit,
        seed=args.seed,
    )

    if args.out_csv:
        save_csv(rows, args.out_csv)

    try:
        plot(rows, args.out_png)
        print(f"Saved plot: {args.out_png}")
        if args.out_csv:
            print(f"Saved CSV:  {args.out_csv}")
    except RuntimeError as e:
        # matplotlib not available; still allow CSV export
        if args.out_csv:
            print(str(e))
            print("Plot skipped; CSV written.")
        else:
            raise


if __name__ == "__main__":
    main()
