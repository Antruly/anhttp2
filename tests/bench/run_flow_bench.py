#!/usr/bin/env python3
"""Alternating full-flow benchmark: anhttp2 C ABI driver vs nghttp2 sessions."""
import os
import statistics
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BENCH = os.environ.get("BENCH_FLOW", os.path.join(ROOT, "build", "bench_flow"))
ITERS = int(os.environ.get("ITERS", "2000"))
ROUNDS = int(os.environ.get("ROUNDS", "9"))
NAMES = ["flow_request_response", "flow_request_response_1k",
         "flow_small_window", "flow_large_stream",
         "flow_push_promise", "flow_close_rst"]


def run(impl):
    cmd = (["taskset", "-c", "0"] if os.environ.get("NO_TASKSET", "") == "" else []) + \
          [BENCH, impl, str(ITERS)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit(f"bench_flow {impl} failed: {p.stderr[:400]}")
    out = {}
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) == 4:
            name, _, it, ns = parts
            out[name] = (int(it), int(ns))
    return out


def main():
    samples = {n: {"anhttp2": [], "nghttp2": []} for n in NAMES}
    iters = {}
    load0 = open("/proc/loadavg").read().strip()
    for r in range(ROUNDS):
        order = ["anhttp2", "nghttp2"] if r % 2 == 0 else ["nghttp2", "anhttp2"]
        for impl in order:
            res = run(impl)
            for n in NAMES:
                it, ns = res[n]
                iters[n] = it
                samples[n][impl].append(ns / it)
    load1 = open("/proc/loadavg").read().strip()
    raw_path = os.environ.get("RAW_JSON", "")
    if raw_path:
        import json
        with open(raw_path, "w") as f:
            json.dump({"rounds": ROUNDS, "iters": ITERS,
                       "pinned_core": 0 if os.environ.get("NO_TASKSET", "") == "" else None,
                       "loadavg_start": load0, "loadavg_end": load1,
                       "samples_ns_per_op": samples}, f, indent=2)
    print(f"Full-flow benchmark: {ROUNDS} alternating rounds, iters={ITERS}, "
          f"pinned_core={'0' if os.environ.get('NO_TASKSET', '') == '' else None}")
    print("| workload | anhttp2 ns/op | nghttp2 ns/op | nghttp2/anhttp2 | ops |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for n in NAMES:
        a = statistics.median(samples[n]["anhttp2"])
        g = statistics.median(samples[n]["nghttp2"])
        print(f"| {n} | {a:.1f} | {g:.1f} | {g / a:.2f}x | {iters[n]} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
