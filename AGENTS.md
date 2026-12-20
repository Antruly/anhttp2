# AGENTS.md

Guidance for automated contributors working in this repository. Humans should
read [CONTRIBUTING.md](CONTRIBUTING.md) and
[docs/BENCHMARKS.md](docs/BENCHMARKS.md).

## What this repository is

anhttp2 is a strict RFC 9113 HTTP/2 and RFC 7541 HPACK sans-IO library written
in AnLang. It provides:
- frame parsing/serialisation for the 10 standard frame types plus unknown
  frames, with connection vs stream error classification;
- complete HPACK decoding/encoding (Huffman, dynamic table, table size updates,
  header list size);
- HTTP message header semantic validation aligned with `nghttp2_http.c`;
- an incremental connection/stream state machine with flow control and event
  accessors (`conn_feed`, `conn_ev_*`), plus standalone frame/HPACK APIs;
- a CLI (`build/anhttp2`) used by tests and differential harnesses.

Sources live in `src/{model,util,tables,huffman,frame,hpack,http,conn,main}.anl`.
The AnLang compiler and standard library are external toolchain inputs under
`~/projects/anhttp2-refs/toolchain/` (or a checkout of Antruly/AnLangCode).
Reference implementations under `~/projects/anhttp2-refs/` and
`~/projects/AnLangCode*` are read-only; never modify the compiler or references
to make a test or benchmark pass.

## Build and verify

```sh
make check
make build
make test                 # logic, RFC vectors, diff, split, fuzz
make diff-test            # verilith-h2, nghttp2, hidi differentials
make split-test
make bench                # five-column alternating benchmark
REPEATS=1 ROUNDS=15 ./tests/bench/run_bench.sh
```

Optional oracles (verilith-h2 Rust, nghttp2 C, hidi/hpack C++) live in the
workspace references. When an oracle is unavailable the diff scripts print a
`skipped` line; record skips honestly.

## Rules

- Follow [CONTRIBUTING.md](CONTRIBUTING.md): Conventional Commits, tests and
  docs in the same change, no weakening tests, no assistant/tool names in
  commits, PR descriptions or docs.
- Never claim a validation ran if it did not. Paste commands and observed
  results; say `not verified` when a check was skipped.
- Keep nghttp2 strict semantics as the functional authority. Document every
  deliberate difference in `docs/COMPLIANCE.md` with an RFC citation and update
  the whitelist in `tests/diff_test.py`.
- Do not change benchmark message sets, iteration counts or measured workloads
  to hide a performance gap. Keep `messages.py` and the five-column protocol.
- Keep README / README.zh-CN / COMPLIANCE / BENCHMARKS in sync with actual test
  and benchmark outputs.
- AnLang note: `and`/`or` are binary; `if` statement branches are `(do ...)`;
  `drop` unused locals/results; `(set ...)` targets must be initialized on all
  paths; avoid duplicate local names in one function.
- Do not commit build outputs, caches, reference sources or local absolute paths
  outside documented Makefile defaults.
