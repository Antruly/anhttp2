<div align="center">

# anhttp2

**A sans-IO HTTP/2 (RFC 9113) and HPACK (RFC 7541) library in AnLang**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![language](https://img.shields.io/badge/language-AnLang-2b6cb0)](https://github.com/Antruly/AnLangCode)
[![HTTP/2](https://img.shields.io/badge/HTTP%2F2-RFC%209113-0f766e)](docs/COMPLIANCE.md)
[![HPACK](https://img.shields.io/badge/HPACK-RFC%207541-0f766e)](docs/COMPLIANCE.md)

[Compliance](docs/COMPLIANCE.md) · [Benchmarks](docs/BENCHMARKS.md) ·
[Contributing](CONTRIBUTING.md) · [中文](README.zh-CN.md)

</div>

## Overview

anhttp2 is a pure-AnLang, sans-IO implementation of the HTTP/2 framing layer,
HPACK header compression, HTTP message semantic checks and a receive-side
connection/stream state machine with flow control. It targets the strict
semantics of nghttp2 1.72.0 and is cross-checked against nghttp2, verilith-h2
and hidi/hpack.

- **Frames**: all 10 standard frame types (DATA, HEADERS, PRIORITY, RST_STREAM,
  SETTINGS, PUSH_PROMISE, PING, GOAWAY, WINDOW_UPDATE, CONTINUATION) and unknown
  frames, parse and serialise, connection vs stream error classification.
- **HPACK**: integers, raw/Huffman strings with EOS + padding validation, static
  table, dynamic table with eviction and size updates, header list size,
  incremental indexing/without indexing/never indexed, strict
  COMPRESSION_ERROR.
- **HTTP semantics**: pseudo-header ordering/duplication, lowercase names,
  forbidden connection headers, `te: trailers`, content-length consistency,
  request/response/trailer validation.
- **Connection**: server preface, SETTINGS application (including
  ENABLE_CONNECT_PROTOCOL/NO_RFC7540_PRIORITIES and a sans-IO SETTINGS ACK
  timeout), CONTINUATION sequencing, stream id/state rules, flow control
  windows (exact padded DATA accounting), MAX_CONCURRENT_STREAMS,
  MAX_HEADER_LIST_SIZE, PING/GOAWAY/RST_STREAM/PRIORITY, incremental split-safe
  `conn_feed`, event queue and header accessors.
- **Full bidirectional driver**: request/response/headers/DATA submission,
  optional DATA/HEADERS padding, server push (`PUSH_PROMISE` + promised
  streams), two-phase graceful shutdown/drain, 1xx response sequencing,
  duplicate/cookie handling, extended CONNECT `:protocol` gating, ALTSVC/
  ORIGIN/PRIORITY_UPDATE extension frames, RFC 9218 Priority parsing, stream
  user_data and opt-in close events, borrowed views and batch event reads.

## Quick start

```sh
make check
make build
make test          # logic_test, RFC vectors, diff, split, fuzz
make lib           # C ABI shared library build/libanhttp2.so
make capi-test     # C ABI ctypes/C11 smoke + bidirectional driver smoke
make bench         # five-column alternating benchmark (needs dev references)
make bench-capi    # C ABI microbenchmark on the same message bundle
```

The default toolchain paths point at the local AnLangCode checkout
(`/home/zwy/projects/AnLangCode/build/anlangc` and
`/home/zwy/projects/AnLangCode/anlang/lib/std`), which provides the byte-buffer
and unchecked-SIMD primitives used by the optimized paths. Override with
`ANLANGC=... ANLANG_STD=...` or the reference directory variables documented in
the Makefile to use another checkout or snapshot.

CLI smoke test (`build/anhttp2` reads one test case per stdin line):

```sh
printf '16384 1 000000000400000000\n' | ./build/anhttp2 frame
printf '8192 1 4882... \n' | ./build/anhttp2 hpack-decode   # <max_table> <max_list> <nblocks> <hex...>
printf 'req 4 3a6d6574686f64 474554 ...\n' | ./build/anhttp2 http
```

Modes: `frame`, `huff-encode`, `huff-decode`, `hpack-decode`, `hpack-encode`,
`http`, `conn`.

## API

Header spans use a caller-owned `std.vec` of `u32` with four words per header
(`[name_off, name_len, value_off, value_len]` into a byte pool string). Accessors
`hdr_count`, `hdr_name`, `hdr_value` live in `src/model.anl`.

### Frame layer (`src/frame.anl`)

```lisp
(frame_parse buf off len max_frame_size) ; server receiver
(frame_parse_role buf off len max_frame_size role) ; role 0 client, 1 server
(frame_ser_data ...) (frame_ser_headers ...) (frame_ser_priority ...)
(frame_ser_rst ...) (frame_ser_settings ...) (frame_ser_push_promise ...)
(frame_ser_ping ...) (frame_ser_goaway ...) (frame_ser_window_update ...)
(frame_ser_continuation ...) (frame_ser_unknown ...)
```

`frame_parse` returns a `frame_view` with `status` (`fv_incomplete`,
`fv_frame`, `fv_conn_error`, `fv_stream_error`), `need`, error code/stream,
frame header fields and spans (`payload_off/len`, `data_off/len`, `pad_len`,
priority, promised stream, opaque, setting count).

### HPACK (`src/hpack.anl`, `src/huffman.anl`)

```lisp
(let dec (call hpack_dec_new max_table_size))
(call hpack_dec_set_max_header_list_size dec max_list)
(let r (call hpack_dec_decode dec block off len spans)) ; body string + spans
(call hpack_dec_free dec)

(let enc (call hpack_enc_new max_table_size))
(call hpack_enc_set_table_size enc new_size)       ; emits size update on next block
(call hpack_enc_set_huffman enc false)             ; optional toggle
(let out (call hpack_enc_encode enc body spans))   ; encode_result { ok, data, err }
(call hpack_enc_free enc)
```

`huffman_encode`, `huffman_decode`, `huffman_decode_into(out_bytes, s, off, len)`
and append-style helpers live in `src/huffman.anl`. `huffman_decode` returns a
new `buf_result` string; `huffman_decode_into` decodes into a caller-owned
reusable `bytes` buffer without allocating a result string.

### HTTP semantics (`src/http.anl`)

`http_validate_request(body, spans, connect_protocol)`,
`http_validate_response(body, spans)`, `http_validate_trailer(body, spans)` and
`http_content_length(body, spans)` return 0 on success / non-zero on malformed
input (mapped by the connection to stream `PROTOCOL_ERROR`).

### Connection state machine (`src/conn.anl`)

```lisp
(let h (call conn_new_ex role max_frame_size max_header_list_size max_conc initial_window))
;; or (conn_new role); conn_set_local_settings configures limits before feeding
(let r (call conn_feed h buf off len)) ; feed_result { status, consumed, error_code, stream_id }
(let n (call conn_ev_count h))         ; events for the most recent feed
(call conn_ev_type h i)                ; ev_data / ev_headers / ...
(call conn_ev_stream h i)
(call conn_ev_flags h i)
(call conn_ev_data h i buf)            ; zero-copy slice into fed buf, or pinned slice if reassembled
(call conn_ev_hdr_count h i)
(call conn_ev_hdr_name h i j) (call conn_ev_hdr_value h i j)
(call conn_begin_stream h)             ; local stream for client requests
(call conn_window_update_local h stream inc) ; replenish receive windows
(call conn_free h)
```

Events are cleared at the start of each `conn_feed`; consume them before the
next feed. DATA and unknown-frame payloads reference the buffer passed to
`conn_feed` (zero-copy), while frames completed across feed boundaries are
returned as pinned slices so offsets remain valid. Header events merge
HEADERS/PUSH_PROMISE plus CONTINUATION into one decoded list; HPACK errors are
connection `COMPRESSION_ERROR`, semantic errors are stream `PROTOCOL_ERROR`.

### C ABI (`include/anhttp2.h`, `src/capi.anl`)

`make lib` builds `build/libanhttp2.so` exporting 146 `anhttp2_*` C symbols for
C/C++ consumers (for example a libuvcpp HTTP/2 layer): HPACK decoder/encoder
handles with result accessors and table size updates, a per-header flags
variant `hpack_enc_encode_flags` for never-indexed/sensitive and without-index
headers, frame parsing with field/settings/payload accessors and builders for
all standard frames plus unknown frames, and a bidirectional connection driver
(`conn_new`/`conn_feed` events plus `conn_start`/`submit_request`/
`submit_response`/`submit_headers`/`submit_data` for HPACK-encoded
HEADERS/CONTINUATION and flow-controlled DATA, SETTINGS/PING/WINDOW_UPDATE/
RST_STREAM/GOAWAY/PRIORITY submission, automatic ACKs and WINDOW_UPDATE policy,
shared encoder/decoder table synchronization, partial-drain `conn_poll` output
and setting/state/error accessors). Outputs use the anhttp1/anjson
caller-buffer contract (size query, `BUFFER_TOO_SMALL` + required length,
optional NUL), and `anhttp2_error_name`/`anhttp2_hpack_error_name` name codes.
Handles are single-threaded; the AnLang runtime has unlocked global allocation
state, so isolate runtimes per thread or lock externally. `ldd` depends only on
libc. See [docs/C_API.md](docs/C_API.md) for ownership, driver policy, error
codes, the full symbol list and remaining libuvcpp integration gaps.

## Compliance and testing

- `tests/logic_test.anl`: RFC 7541 Appendix C encode/decode byte assertions,
  Huffman edge cases, frame round trips and errors, HTTP semantic checks,
  connection behaviour.
- `tests/rfc_test.py`: RFC 7541 Appendix C.1-C.4 decode vectors and C.1/C.2
  byte-exact encode, plus dynamic table size update/continuation checks
  (`C.5`/`C.6` in the brief).
- `tests/diff_test.py`: frame corpus vs verilith-h2 (2464 cases: 2448 exact,
  16 classified whitelist differences — padding error-class and PRIORITY
  self-dependency), frame header/validation vs hidi (467 + 406 cases, 0
  mismatches), HPACK vs nghttp2 (1717/1717) and hidi (1714/1717; hidi is lenient
  on 3 malformed Huffman cases), encoder round-trip (600/600).
- `tests/split_test.py`: 9 connection corpora, every single-byte split point
  plus byte-by-byte feeding (744 split feeds, all identical).
- `tests/fuzz_test.py`: 301 random connection streams split-equivalent, 1500
  random HPACK blocks, 600 Huffman round trips, 800 random Huffman inputs.
- `tests/capi_smoke.py` (ctypes, 14,611 checks) and `tests/capi_c_smoke.c`
  (89 checks): HPACK vectors/errors/table updates/flags, frame parse/build
  roundtrips and error paths, connection events/split/preface/stream/window
  behaviour, invalid handles and buffer semantics; HPACK and frame results are
  cross-checked against the existing `build/anhttp2` CLI paths.
- `tests/capi_driver_smoke.py` (ctypes, 9,114 checks) and
  `tests/capi_c_driver_smoke.c` (C11, 63 checks): in-memory client <-> server
  driver sessions covering SETTINGS negotiation and ACK accounting, request/
  response/multi-stream/trailer flows, HEADERS+CONTINUATION splitting and split
  feeds, sensitive header flags, flow-control blocking/resume with automatic
  and explicit WINDOW_UPDATE, SETTINGS initial-window adjustment, PING auto/
  explicit ACK, RST_STREAM/GOAWAY (including auto GOAWAY on connection error),
  partial poll retries, HPACK table-size sync and error/invalid-handle paths;
  emitted frames/blocks are also checked with the standalone frame/HPACK APIs.
  Run with `make capi-driver-test` (also part of `make capi-test`).
- `tests/capi_feature_smoke.py` (ctypes, 688 checks) and
  `tests/capi_c_feature_smoke.c` (C11, 18 checks): extended CONNECT, server
  push, padded DATA/HEADERS + flow-control accounting, 1xx/cookie/duplicates,
  graceful shutdown/drain, SETTINGS timeout, ALTSVC/ORIGIN/PRIORITY_UPDATE,
  RFC 9218 parsing and urgency/incremental/fairness scheduling, opt-in
  AUTO_RST_STREAM and cookie splitting, stream user_data/close events,
  borrowed views and batch event reads.
- `tests/capi_leak_test.c` (`make capi-leak-test`): 0 KB RSS growth after
  warmup for 0/1 KiB/16 KiB bodies and 100k 1-byte request cycles; RSS settles
  after `conn_free`.
- `tests/h2spec_test.sh` + `tests/h2spec_server.py`: optional h2spec 2.6.0 h2c
  run against the library-driven C ABI server (146/146 verified).
- See [docs/COMPLIANCE.md](docs/COMPLIANCE.md) for the whitelist, RFC citations
  and known limitations; C ABI details are in [docs/C_API.md](docs/C_API.md).

## Benchmarks

Five-column harness in `tests/bench/`: nghttp2 `-O3`, nghttp2 `-O3
-march=native`, hidi (hpacklib + h2protocol), anhttp2 `--cpu native`, anhttp2
`--cpu baseline`. Workloads: `hpack_decode_browser`, `hpack_decode_100`,
`hpack_encode_browser`, `hpack_encode_100`, `huffman_decode`,
`frame_parse_small`, `data_16k`, `request_stream`, `headers_block`.

A separate C ABI microbenchmark (`make bench-capi`), a full-flow benchmark
against nghttp2 sessions (`make bench-flow`), and leak/RSS results are recorded
in [docs/BENCHMARKS.md](docs/BENCHMARKS.md), with raw JSON/CSV captures under
`results/`. Round 9 (`3 x 15` alternating rounds, `taskset -c 0`, host load
~6-7) measured **9/9 >= 2.24x** vs nghttp2 (2.24x-11.56x) on the nine
workloads; vs hidi 7/9 >= 2x (`hpack_decode_browser` 2.11x,
`hpack_decode_100` 2.65x, `hpack_encode_browser` 6.92x,
`hpack_encode_100` 2.59x, `frame_parse_small` 5.38x, `request_stream` 4.31x,
`headers_block` 2.22x), with `huffman_decode` 1.72x (caller-buffer
`huffman_decode_into` 2.35x hidi, 6014.6 ns, 2336 KB RSS) and `data_16k` 1.68x
(checksum/u8x32 harness bound) not met; no workloads, iterations, message sets
or checksum semantics were changed. The 45-round full-flow capture is 2.28x-3.27x
faster than nghttp2 for request/response (3.27x), 1 KiB (2.88x), small-window
(2.28x) and push (2.57x), 0.49x on 32 KiB stream (three mandatory C ABI copies
vs one nghttp2 provider copy; measured 32 KiB copy floor ~966 ns) and 1.15x on
RST close (reported gap). Peak RSS is 10,384 KB (anhttp2 native; nghttp2
1,988-2,052 KB, hidi 3,940 KB). `make capi-leak-test` reports 0 KB RSS growth
after warmup for 0/1 KiB/16 KiB bodies and 100k 1-byte requests. C ABI
`frame_parse_small` is 42.5 ns / 9.25x direct (Ir/op 682);
`hpack_encode_browser` C ABI is 145.6 ns. h2spec 2.6.0 h2c harness: 146/146.
See `docs/BENCHMARKS.md` for full tables and raw captures.

## Status

Pre-1.0. Receive and bidirectional driver, HTTP semantics, server push,
padding, graceful shutdown, extension frames, RFC 9218 parsing and simplified
urgency/incremental scheduling of blocked outbound DATA, opt-in automatic
RST_STREAM and cookie splitting, borrowed C ABI views/batch events and h2spec
146/146 are implemented and tested. Remaining limits: no RFC 7540 dependency
tree or weight scheduler and no automatic parsing/application of `priority`
headers or PRIORITY_UPDATE payloads (the explicit priority APIs are used), no
function-pointer callback layer (explicit event contract instead), and
send-side HTTP validation remains deliberately basic. See [CHANGELOG.md](CHANGELOG.md)
and [docs/COMPLIANCE.md](docs/COMPLIANCE.md).

## License

MIT — see [LICENSE](LICENSE). Development references (nghttp2, hidi, hpack,
verilith-h2) are used only for comparison and are not distributed; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
