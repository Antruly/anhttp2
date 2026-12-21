#!/usr/bin/env python3
"""C ABI microbenchmark driver for anhttp2 (not an HttpArena result).

Uses the same tests/bench/messages.bin bundle as the five-column benchmark
and measures C ABI calls with ns/op and Callgrind Ir/op. Optionally compares
against the direct AnLang benchmark binary (build/bench_anhttp2) when present;
the C ABI copies inputs internally and allocates result handles, while the
direct API is zero-copy.
"""
import os
import shutil
import statistics
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import messages  # noqa: E402

BENCH = os.environ.get("BENCH_CAPI", os.path.join(ROOT, "build", "bench_capi"))
DIRECT = os.environ.get("BENCH_ANHTTP2", os.path.join(ROOT, "build", "bench_anhttp2"))
BUNDLE = os.environ.get("BUNDLE", os.path.join(ROOT, "tests", "bench", "messages.bin"))

# (row name, bundle entry idx, mode, callgrind toggle, default iters, warmup,
#  direct benchmark entry index for reference or None)
WORKLOADS = [
    ("hpack_decode_browser_full", 0, "decode_full", "run_decode_full", 3000, 100, 0),
    ("hpack_decode_browser_reuse", 0, "decode_reuse", "run_decode_reuse", 3000, 100, 0),
    ("hpack_decode_100_full", 1, "decode_full", "run_decode_full", 1500, 50, 1),
    ("hpack_decode_100_reuse", 1, "decode_reuse", "run_decode_reuse", 1500, 50, 1),
    ("hpack_encode_browser", 2, "encode", "run_encode", 3000, 100, 2),
    ("hpack_encode_100", 3, "encode", "run_encode", 1500, 50, 3),
    ("frame_parse_small", 5, "parse_small", "run_parse_small", 250, 10, 5),
    ("frame_build_small", 5, "build_small", "run_build_small", 250, 10, None),
    ("data_16k_parse", 6, "data_parse", "run_data_parse", 1000, 50, None),
    ("data_16k_parse_copy", 6, "data_parse_copy", "run_data_parse_copy", 1000, 50, None),
]


def run_binary(idx, mode, iters, warmup):
    cmd = [BENCH, BUNDLE, "--only", str(idx), "--mode", mode,
           "--iters", str(iters), "--warmup", str(warmup)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit(f"bench_capi failed: {p.stderr[:400]}")
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) == 8 and parts[0] == "entry" and parts[2] == "mode":
            return int(parts[5]), int(parts[7])
    raise SystemExit(f"missing output for idx={idx} mode={mode}: {p.stdout!r}")


def run_ir(idx, mode, toggle):
    valgrind = shutil.which("valgrind")
    if not valgrind:
        return None
    with tempfile.TemporaryDirectory(prefix="anhttp2-capi-cg-") as td:
        out = os.path.join(td, "callgrind.out")
        cmd = [
            valgrind, "--tool=callgrind", "--collect-atstart=no",
            "--toggle-collect=" + toggle,
            "--callgrind-out-file=" + out,
            BENCH, BUNDLE, "--only", str(idx), "--mode", mode,
            "--iters", "1", "--warmup", "0",
        ]
        p = subprocess.run(cmd, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        if p.returncode != 0 or not os.path.exists(out):
            return None
        with open(out, "r", encoding="latin1") as f:
            for line in f:
                if line.startswith("summary:"):
                    return int(line.split()[1])
    return None


def run_direct():
    if not os.path.exists(DIRECT):
        return None
    p = subprocess.run([DIRECT, BUNDLE], capture_output=True, text=True)
    if p.returncode != 0:
        return None
    res = {}
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) == 6 and parts[0] == "entry":
            idx = int(parts[1])
            iters = int(parts[3])
            ns = int(parts[5])
            res[idx] = ns / iters if iters else None
    return res


def main():
    rounds = int(os.environ.get("ROUNDS", "9"))
    if not os.path.exists(BENCH):
        raise SystemExit("missing bench_capi; run make bench-capi")
    if not os.path.exists(BUNDLE):
        messages.write_bundle(BUNDLE)
    samples = {w[0]: [] for w in WORKLOADS}
    load0 = open("/proc/loadavg").read().strip()
    for r in range(rounds):
        seq = WORKLOADS if (r % 2 == 0) else list(reversed(WORKLOADS))
        for name, idx, mode, toggle, iters, warmup, direct in seq:
            ops, ns = run_binary(idx, mode, iters, warmup)
            samples[name].append(ns / ops if ops else float("nan"))
    irs = {}
    for name, idx, mode, toggle, iters, warmup, direct in WORKLOADS:
        if mode == "parse_small" or mode == "build_small":
            # one pass in callgrind; --iters 1 = one bundle pass of 20 frames
            ops, _ = run_binary(idx, mode, 1, 0)
            ir = run_ir(idx, mode, toggle)
            irs[name] = ir / ops if (ir is not None and ops) else None
        else:
            ir = run_ir(idx, mode, toggle)
            irs[name] = ir
    direct_ns = run_direct()
    raw_path = os.environ.get("RAW_JSON", "")
    if raw_path:
        import json
        with open(raw_path, "w") as f:
            json.dump({"rounds": rounds,
                       "pinned_core": 0 if shutil.which("taskset") else None,
                       "loadavg_start": load0,
                       "loadavg_end": open("/proc/loadavg").read().strip(),
                       "samples_ns_per_op": samples, "ir_per_op": irs},
                      f, indent=2)
    print(f"C ABI microbenchmark: {rounds} alternating rounds, "
          f"pinned_core={'0' if shutil.which('taskset') else None}, "
          f"bundle={os.path.relpath(BUNDLE, ROOT)}")
    print("C ABI parse/decode/encode calls copy input/heap handles and copy "
          "headers into caller buffers; direct AnLang column is the zero-copy "
          "library benchmark on the same bundle. Not an HttpArena result.")
    print()
    print("| workload | C ABI ns/op | C ABI Ir/op | direct anhttp2 ns/op | "
          "C ABI/direct |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for name, idx, mode, toggle, iters, warmup, direct in WORKLOADS:
        v = statistics.median(samples[name])
        ir = irs[name]
        d = direct_ns.get(direct) if (direct_ns is not None and direct is not None) else None
        print("| %s | %.1f | %s | %s | %s |" % (
            name, v,
            ("%d" % ir) if ir is not None else "-",
            ("%.1f" % d) if d is not None else "-",
            ("%.2fx" % (v / d)) if d not in (None, 0) else "-"))
    if any(v is None for v in irs.values()):
        print("\nIr: skipped some/all columns (valgrind/callgrind unavailable or failed)")
    else:
        print("\nIr: Callgrind Ir per operation, collected only inside the "
              "measured helper (includes C ABI input copy, handle alloc/free "
              "and header/payload copy accessors).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
