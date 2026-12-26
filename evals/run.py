"""Predicts each speedup from one recording, then really makes that function faster and compares."""

import asyncio
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

import workloads

from headroom import Profiler

HERE = Path(__file__).parent
FACTORS = (0.25, 0.5, 0.75)


def measure(work, repeats=5):
    """Median total time and median average latency (None if the program has no requests)."""
    times, latencies = [], []
    for _ in range(repeats):
        workloads.LATENCY.clear()
        start = time.perf_counter()
        asyncio.run(work())
        times.append(time.perf_counter() - start)
        latencies.append(statistics.mean(workloads.LATENCY) if workloads.LATENCY else 0)
    return statistics.median(times), statistics.median(latencies) or None


def main():
    server = subprocess.Popen([sys.executable, HERE / "slow_server.py"], stdout=subprocess.PIPE)
    server.stdout.readline()
    try:
        evaluate()
    finally:
        server.terminate()


def evaluate():
    rows = []
    for work, names in workloads.ALL.items():
        profile = Profiler(HERE).run(work())
        inside = profile.functions()
        total = sum(inside.get(n, 0) for n in inside if n.split(".")[-1] == work.__name__) or profile.elapsed
        base, base_latency = measure(work)
        for name in names:
            full = next(n for n in inside if n.split(".")[-1] == name)
            for factor in FACTORS:
                predicted, spans = profile.what_if(full, factor)
                workloads.SPEED = {name: 1 - factor}
                total_now, latency_now = measure(work)
                real = 1 - total_now / base
                workloads.SPEED = {}
                share = min(1, inside[full] / total) * factor
                rows.append(
                    {"work": work.__name__, "function": name, "faster": factor, "predicted": predicted, "real": real, "share": share}
                )
                if base_latency:
                    rows[-1] |= {"latency_predicted": spans["request"], "latency_real": 1 - latency_now / base_latency}
                print(
                    f"{work.__name__:22} {name:13} {factor:4.0%}  predicted {predicted:6.1%}  real {real:6.1%}  usual {share:6.1%}",
                    flush=True,
                )
    error = [abs(r["predicted"] - r["real"]) for r in rows]
    usual = [abs(r["share"] - r["real"]) for r in rows]
    waits = [abs(r["latency_predicted"] - r["latency_real"]) for r in rows if "latency_real" in r]
    summary = {
        "predictions": len(rows),
        "mean_error": statistics.mean(error),
        "worst_error": max(error),
        "within_3_points": sum(e <= 0.03 for e in error),
        "latency_predictions": len(waits),
        "latency_mean_error": statistics.mean(waits),
        "latency_worst_error": max(waits),
        "usual_mean_error": statistics.mean(usual),
        "usual_worst_error": max(usual),
    }
    print(json.dumps(summary, indent=1))
    (HERE / "results.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
