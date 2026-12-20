#!/usr/bin/env python3
"""Run the benchmark binaries in alternating order, pinned to core 0 when
taskset is available, and report median/min ns per operation.

Tools:
  nghttp2_o3         clang -O3, links libnghttp2.a
  nghttp2_native     clang -O3 -march=native, links libnghttp2.a
  hidi               clang++ -O3 -march=native, hpacklib + h2protocol
  anhttp2_native     anlangc build --cpu native
  anhttp2_baseline   anlangc build --cpu baseline
"""
import json
import os
import re
import statistics
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import messages

TOOLS = [
    ("nghttp2_o3", "BENCH_NGHTTP2", ["build", "bench_nghttp2"]),
    ("nghttp2_native", "BENCH_NGHTTP2_NATIVE", ["build", "bench_nghttp2_native"]),
    ("hidi", "BENCH_HIDI", ["build", "bench_hidi"]),
    ("anhttp2_native", "BENCH_ANHTTP2", ["build", "bench_anhttp2"]),
    ("anhttp2_baseline", "BENCH_ANHTTP2_BASELINE", ["build", "bench_anhttp2_baseline"]),
]


def run_one(cmd, bundle, pin):
    full = (["taskset", "-c", "0"] if pin else []) + [cmd, bundle]
    p = subprocess.run(full, capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("bench failed %s: %s" % (cmd, p.stderr[:400]))
    res = {}
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) == 6 and parts[0] == "entry":
            res[int(parts[1])] = (int(parts[3]), int(parts[5]))
    return res


def measure_rss(cmd, bundle):
    timebin = "/usr/bin/time"
    if not os.path.exists(timebin):
        return None
    p = subprocess.run([timebin, "-f", "%M", cmd, bundle], capture_output=True, text=True)
    if p.returncode != 0:
        return None
    try:
        return int(p.stderr.strip().splitlines()[-1])
    except ValueError:
        return None


def main():
    rounds = int(os.environ.get("ROUNDS", "15"))
    repeats = int(os.environ.get("REPEATS", "1"))
    pin = os.environ.get("NO_TASKSET", "") == ""
    bundle = os.environ.get("BUNDLE", os.path.join(ROOT, "tests", "bench", "messages.bin"))
    if not os.path.exists(bundle):
        messages.write_bundle(bundle)
    tools = {}
    for name, env, rel in TOOLS:
        path = os.environ.get(env, os.path.join(ROOT, *rel))
        if os.path.exists(path):
            tools[name] = path
        else:
            sys.stderr.write("warning: %s missing at %s; skipping\n" % (name, path))
    if "nghttp2_o3" not in tools or "hidi" not in tools or "anhttp2_native" not in tools:
        raise SystemExit("required benchmark binary missing; run `make build-bench`")
    tool_names = [t[0] for t in TOOLS if t[0] in tools]
    names = messages.BENCH_NAMES
    samples = {k: {i: [] for i in range(len(names))} for k in tool_names}
    for rep in range(repeats):
        for r in range(rounds):
            seq = tool_names if (r + rep) % 2 == 0 else list(reversed(tool_names))
            for name in seq:
                out = run_one(tools[name], bundle, pin)
                for idx, (iters, ns) in out.items():
                    samples[name][idx].append((ns * 1.0) / iters)
    result = {"rounds": rounds, "repeats": repeats,
              "samples_per_tool_message": rounds * repeats,
              "pinned_core": 0 if pin else None, "messages": []}
    for idx, mname in enumerate(names):
        row = {"name": mname}
        for k in tool_names:
            vals = samples[k][idx]
            row[k] = {
                "median_ns": statistics.median(vals),
                "min_ns": min(vals),
                "max_ns": max(vals),
                "samples": len(vals),
            }
        result["messages"].append(row)
    rss = {}
    for k, path in tools.items():
        r = measure_rss(path, bundle)
        if r is not None:
            rss[k] = r
    result["peak_rss_kb"] = rss
    print(json.dumps(result, indent=2))
    print()
    print("| workload | nghttp2 -O3 (ns) | nghttp2 native (ns) | hidi (ns) | anhttp2 native (ns) | anhttp2 baseline (ns) | nghttp2/anhttp2 | hidi/anhttp2 |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")

    def f(row, key):
        return row[key]["median_ns"] if key in row else float("nan")

    for row in result["messages"]:
        a = f(row, "anhttp2_native")
        print("| %s | %.1f | %.1f | %.1f | %.1f | %.1f | %.2fx | %.2fx |" % (
            row["name"], f(row, "nghttp2_o3"), f(row, "nghttp2_native"),
            f(row, "hidi"), a, f(row, "anhttp2_baseline"),
            f(row, "nghttp2_o3") / a if a == a else float("nan"),
            f(row, "hidi") / a if a == a else float("nan")))
    if rss:
        print()
        print("Peak RSS (KB): " + ", ".join("%s=%d" % (k, v) for k, v in rss.items()))
    print()
    print("Runs: %d x %d alternating rounds = %d samples/tool/workload (median ns/op, taskset -c 0)"
          % (repeats, rounds, repeats * rounds))
    print("Compile flags: nghttp2=-O3 / -O3 -march=native; hidi=-O3 -march=native; "
          "anhttp2=--cpu native / baseline")
    return 0


if __name__ == "__main__":
    sys.exit(main())
