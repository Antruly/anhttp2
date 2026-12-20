# Contributing to anhttp2

anhttp2 welcomes focused bug fixes, RFC 9113/7541 compliance tests, differential
corpus additions, documentation improvements and performance work that keeps the
strict HTTP/2 and HPACK semantics unchanged. For changes to the public API,
error classification, compliance whitelist or benchmark methodology, open an
issue first so the direction is agreed before the code.

anhttp2 follows the same model as the AnLang repositories: automation may help
prepare changes, but a human maintainer is responsible for every change and its
validation evidence.

## Development setup

Requirements:

- the AnLang toolchain (`anlangc` plus the standard library), typically from
  the workspace snapshot under `~/projects/anhttp2-refs/toolchain/` or a
  checkout of [Antruly/AnLangCode](https://github.com/Antruly/AnLangCode) with
  its `anlang` submodule;
- `clang`, `clang++` and GNU Make;
- Python 3 for the test harnesses;
- optional: Rust/Cargo for the verilith-h2 frame oracle; nghttp2 static library
  and hidi/hpack C++ sources for the C/C++ differentials and benchmarks.

The Makefile accepts overrides:

```sh
make ANLANGC=/path/to/anlangc ANLANG_STD=/path/to/std check build
make test
make diff-test
make split-test
make bench
```

Common checks:

```sh
make check                  # anlangc check on src/*.anl, logic_test, bench
make build                  # build/anhttp2, build/logic_test, build/bench_anhttp2
./tests/run_tests.sh        # logic, RFC vectors, diff, split, fuzz
make diff-test              # verilith-h2 / nghttp2 / hidi differentials
make split-test             # split-invariance tests
make bench                  # five-column alternating benchmark
```

The differential and benchmark oracles live outside the repository under
`~/projects/anhttp2-refs/` (or paths passed through the Makefile variables).
When an optional reference is unavailable, the corresponding test prints a
`skipped` line rather than failing; record skips honestly in the PR.

## Reporting issues

Include the actual result, the shortest reproduction (hex frame or HPACK block
plus the CLI command or API calls), the AnLang compiler version, OS/architecture,
clang version, and the relevant `frame_view`, `hpack_result`, `feed_result` or
event fields. For compliance differences, state which oracle (nghttp2 1.72.0,
verilith-h2 0.1.0, or hidi/hpack) you compared against and include the exact
input bytes.

Never claim that a test or benchmark ran if it did not; paste commands and
observed output, and explicitly mark skipped checks.

## Pull request rules

- One topic per PR. Keep commit subjects imperative and under about 72
  characters.
- Commit subjects and PR titles use Conventional Commits:
  `type(scope): imperative outcome`.
  Allowed types: `feat`, `fix`, `docs`, `refactor`, `perf`, `test`, `build`,
  `ci`, `chore`, `revert`.
- Do not add assistant or tool names as co-authors in commits, PR bodies or
  documentation. Sign commits with your own identity.
- Do not weaken or delete a test to make a change pass. New behaviour needs a
  regression test; changed expected vectors must cite the RFC section or oracle.
- Any compliance difference from nghttp2 must be classified in
  `docs/COMPLIANCE.md` with an RFC citation; whitelist entries include the
  category and rationale.
- Keep `README.md`, `README.zh-CN.md`, `docs/COMPLIANCE.md` and
  `docs/BENCHMARKS.md` counts/numbers in sync with the test and benchmark run.
- Use only existing AnLang primitives and the official standard library. Do not
  modify the toolchain snapshot to make a test or benchmark pass.

## Code style

- S-expression `.anl` modules under `src/`, one topic per module.
- Boolean operators are binary in AnLang (`and`/`or` take two operands).
- Statements `if` branches use `(do ...)`; unused results are dropped.
- Keep protocol errors distinguishable as connection vs stream errors and cite
  the RFC section in comments where the rule is subtle.
