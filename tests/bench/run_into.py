#!/usr/bin/env python3
"""Measure the caller-buffer Huffman decode path (`huffman_decode_into`).

The main five-column benchmark keeps `huffman_decode` (returning a new string)
as its `huffman_decode` workload.  Run with the optional `into` argument,
`bench_anhttp2` processes the same bundle but decodes the Huffman entry into a
single reusable bytes buffer.  This script reports that path's median/min
ns/op and peak RSS so the memory cost of the string-returning API can be
compared with the caller-buffer API.
"""
import os
import re
import statistics
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CMD = os.environ.get("BENCH_ANHTTP2", os.path.join(ROOT, "build", "bench_anhttp2"))
BUNDLE = os.environ.get("BUNDLE", os.path.join(ROOT, "tests", "bench", "messages.bin"))
ROUNDS = int(os.environ.get("ROUNDS", "15"))


def run_once():
    p = subprocess.run(["taskset", "-c", "0", CMD, BUNDLE, "into"],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("bench failed: " + p.stderr[:400])
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) == 6 and parts[0] == "entry" and parts[1] == "4":
            return (int(parts[3]), int(parts[5]))
    raise SystemExit("entry 4 not found")


def measure_rss():
    p = subprocess.run(["/usr/bin/time", "-f", "%M", "taskset", "-c", "0",
                        CMD, BUNDLE, "into"], capture_output=True, text=True)
    if p.returncode != 0:
        return None
    try:
        return int(p.stderr.strip().splitlines()[-1])
    except ValueError:
        return None


def main():
    vals = []
    for _ in range(ROUNDS):
        iters, ns = run_once()
        vals.append(ns * 1.0 / iters)
    rss = measure_rss()
    print("huffman_decode_into (reusable caller bytes buffer, same bundle):")
    print("  median %.1f ns/op, min %.1f ns/op (%d samples)" % (
        statistics.median(vals), min(vals), len(vals)))
    if rss is not None:
        print("  peak RSS %d KB" % rss)
    return 0


if __name__ == "__main__":
    sys.exit(main())
