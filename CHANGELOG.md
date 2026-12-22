# Changelog

All notable changes to anhttp2 are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project follows
semantic versioning; while pre-1.0, releases increment the minor version.
Entries are generated from conventional commit subjects.

## [Unreleased]

### Added

- Server push submission (`submit_push_promise`, reserved(local) promised
  streams, PUSH_PROMISE splitting), ENABLE_PUSH send/receive gating.
- Optional DATA/HEADERS padding with exact flow-control deduction on both
  directions.
- Graceful shutdown notice/final GOAWAY drain tracking and SETTINGS ACK timeout
  clock APIs.
- ALTSVC/ORIGIN/PRIORITY_UPDATE frame events/submission, RFC 9218 Priority field
  parser, stream user_data and opt-in STREAM_CLOSE events, `anhttp2_event`
  batch reads and borrowed header/DATA/frame/HPACK views.
- Extended CONNECT `:protocol` gating and token validation, informational 1xx
  response sequencing, duplicate cookie/header preservation, closed-stream
  HEADERS error classification with a bounded recent-closed ring.
- Full-flow benchmark vs nghttp2 sessions (`make bench-flow`), library-driven
  h2spec server/test scripts, C leak/RSS and feature regression tests.
- Simplified RFC 9218 urgency/incremental scheduling of blocked outbound DATA
  with round-robin tie-break; `anhttp2_conn_set_stream_priority` /
  `anhttp2_conn_get_stream_priority` C ABI, default urgency 3.
- Opt-in `ANHTTP2_AUTO_RST_STREAM` (bit 4) queues RST_STREAM for received
  stream errors; opt-in `ANHTTP2_OPT_SPLIT_COOKIE` splits send-side cookie
  values at `;` boundaries.
- Round-9 regression tests: in-place header mutation through validated/encoded
  caches, repeated receiver block memo reuse within one feed, memo
  invalidation on changed blocks, and negative-window pending DATA blocking and
  resume.

### Changed

- Driver fast path serializes control/HEADERS/PUSH_PROMISE/unblocked DATA
  directly into the outgoing queue; blocked DATA remainders keep owned copies.
  Small stream tables scan linearly and rebuild the hash table past 8 streams.
- HPACK encoder uses direct static name/exact tables; frame headers pack into
  one append plus two raw stores.
- C ABI carriers use raw pointer loads/stores and reserved vector appends.
- Huffman decode fast-loop condition trimmed and bounded result copy kept;
  the data_16k checksum folds edge lanes with masked SIMD loads.
- C ABI exports 146 `anhttp2_*` symbols; feature regression tests now cover
  688 ctypes + 18 C checks including scheduling/fairness, auto RST and cookie
  splitting; driver smoke is 9,114 checks.
- Round-9 performance: HPACK encoder output cache keyed by exact header bytes/
  spans/flags and start generation; C ABI validated-header and encoded-block
  caches; receiver header-block memo reuse (including repeated blocks in one
  feed); pending-flush count/epoch fast paths and signed window accounting;
  compact raw event/stream/frame writes; unchecked carrier reads and one-base
  raw frame-parse carrier stores; stronger internal HPACK name hash with
  regenerated static lookup slots; branchless Huffman two-symbol stores.
  Results and measured hard floors are in `docs/BENCHMARKS.md` (round 9).

- Frame layer: 9-byte header plus DATA, HEADERS, PRIORITY, RST_STREAM,
  SETTINGS, PUSH_PROMISE, PING, GOAWAY, WINDOW_UPDATE, CONTINUATION and unknown
  frames; parse/serialise with connection/stream error classification.
- HPACK RFC 7541 decoder/encoder: 4/5/6/7-bit integers, Huffman coding/decoding
  with EOS and padding validation, 61-entry static table, dynamic table with
  32-byte entry overhead and eviction, table size updates, header list size
  tracking and strict COMPRESSION_ERROR reporting.
- HTTP semantic validation (`src/http.anl`) modelled on `nghttp2_http.c`:
  pseudo-header order/duplicates/required fields, lowercase names, forbidden
  connection-specific headers, `te: trailers`, content-length consistency,
  request/response/trailer checks.
- Connection/stream state machine (`src/conn.anl`): server preface, SETTINGS
  application, CONTINUATION sequencing, stream id/parity/state rules, flow
  control windows, WINDOW_UPDATE/DATA overflow checks, GOAWAY/PING/RST/PRIORITY,
  MAX_CONCURRENT_STREAMS, MAX_HEADER_LIST_SIZE, incrementally buffered
  `conn_feed` with an event queue, zero-copy spans into the fed buffer and
  pinned internally-buffered payloads.
- CLI modes: `frame`, `huff-encode`, `huff-decode`, `hpack-decode`,
  `hpack-encode`, `http`, `conn`.
- Tests: AnLang `logic_test` (RFC 7541 Appendix C encode/decode, frame round
  trips, HTTP semantics, connection behaviour), `rfc_test.py`, differential
  suites against nghttp2 1.72.0, verilith-h2 0.1.0 and hidi/hpack,
  split-invariance over every byte boundary, and fuzz corpora.
- Benchmark bundle and five-column harness: nghttp2 `-O3`, nghttp2
  `-O3 -march=native`, hidi C++20, anhttp2 `--cpu native`, anhttp2 `--cpu
  baseline`; workloads `hpack_decode_browser`, `hpack_decode_100`,
  `hpack_encode_browser`, `hpack_encode_100`, `huffman_decode`,
  `frame_parse_small`, `data_16k`, `request_stream`, `headers_block`.
- `huffman_decode_into(out_bytes, s, off, len)`: decode into a caller-owned
  reusable `bytes` buffer; benchmark `into` mode (`tests/bench/run_into.py`)
  reports its timing and peak RSS alongside the string-returning API.
- C ABI shared library (`include/anhttp2.h`, `src/capi.anl`, `make lib` ->
  `build/libanhttp2.so`, 88 exported `anhttp2_*` symbols, libc-only `ldd`):
  HPACK decoder/encoder handles with result accessors, table/list-size limits,
  table size updates, Huffman toggle and header never-index/without-index
  flags (additive `hpack_enc_encode_flags` in `src/hpack.anl`); frame parse
  results with field/settings/payload accessors and builders for all standard
  frame types plus unknown frames; receive-side connection feed/event/stream/
  window/preface helpers; caller-buffer semantics (size query,
  `BUFFER_TOO_SMALL` + required length, optional NUL) and error names.
  Handles are single-threaded with documented runtime isolation requirements;
  receive-only send-side gaps are listed in `docs/C_API.md`.
- C ABI tests and microbenchmark: `tests/capi_smoke.py` (ctypes, 14,611 checks
  with CLI cross-checks), `tests/capi_c_smoke.c` (C11, 89 checks),
  `make capi-smoke` / `make capi-test`, and `make bench-capi`
  (`tests/bench/bench_capi.c` + `bench_capi.py`, ns/op and Callgrind Ir/op on
  the existing message bundle; C ABI microbenchmark, not an HttpArena result).
- Bidirectional connection driver C ABI (27 new `anhttp2_conn_*` symbols,
  115 total): local/peer SETTINGS configuration and negotiation tracking,
  client/server preface start, shared lazy HPACK encoder/decoder table-size
  sync, `submit_request`/`submit_response`/`submit_headers` with HPACK
  HEADERS+CONTINUATION splitting and sensitive flags, flow-controlled
  `submit_data` queue/chunk/resume semantics, SETTINGS/PING/WINDOW_UPDATE/
  RST_STREAM/GOAWAY/PRIORITY submission, automatic ACKs and WINDOW_UPDATE
  replenishment (configurable via `set_auto`), partial-drain
  `poll`/`outgoing_len` byte queue, local receive-window/state/error accessors
  and local/remote stream half-close handling. `make capi-driver-test` runs
  `tests/capi_driver_smoke.py` (ctypes, 9,114 checks) and
  `tests/capi_c_driver_smoke.c` (C11, 63 checks); also part of `make capi-test`.
  `docs/C_API.md` documents driver ownership, automatic policy, flow control,
  stream state and remaining gaps; no driver microbenchmark was added (C ABI
  microbenchmark remains the existing `make bench-capi`).
- Documentation: `docs/C_API.md` (API, ownership, framing, thread safety and
  libuvcpp/HttpArena integration gaps) and C ABI benchmark results in
  `docs/BENCHMARKS.md`.
- Repository rules and documentation aligned with the AnLang repositories.

### Changed

- Performance round 6: Huffman decoding uses split 14-bit consumed-bit and
  symbol tables, a 48-bit refill, a two-step unrolled fast loop, conditional
  16-bit two-symbol stores and a bulk final-segment refill; Huffman encoding
  uses a direct 256x256 left-aligned pair table with a 32-bit shift register
  and four-pair unrolling. HPACK decoding grows the dynamic-table state vector
  geometrically, allocates the decoder output buffer lazily with exact
  capacity, inlines literal/string decoding and avoids helper calls for
  short string lengths; frame SETTINGS validation uses unchecked payload loads
  after the parser's bounds check. All 9 workloads are 2.27x-5.78x nghttp2
  (`huffman_decode` 2.27x, `hpack_encode_100` 2.60x, `hpack_decode_browser`
  2.53x) and 7/9 are >=2x hidi (`huffman_decode` 1.73x, `data_16k` 1.53x);
  legacy full-bundle peak RSS is 10.59 MB (round 5: 10.45 MB, larger read-only
  decode tables) and caller-buffer `into` mode is 2.82 MB (1.84 MB isolated).

- Performance round 5: `data_16k` aligns its 32-byte AVX2 XOR sweep using the
  `bytes.data_addr` base of the frame's bytes buffer (leading/trailing 32 bytes
  folded as byte-lane XORs and the fold rotated by the alignment offset),
  reaching 172.8 ns median (3.87x nghttp2, 1.62x hidi from 1.03x). The Huffman
  decoder writes decoded bytes through a raw output pointer after one reserve /
  length-set and exposes `huffman_decode_into(out_bytes, s, off, len)` for
  caller-owned reusable buffers; `huffman_decode` is 1.80x nghttp2 / 1.42x
  hidi, and the reusable-buffer path peaks at ~2.6 MB for the full bundle
  (`tests/bench/run_into.py`, old string API ~10.4 MB with ~8 MB retained
  immutable strings). Connection continuation blocks reuse a `bytes` buffer
  (removing retained per-block strings), HTTP span validation reads raw `u32`
  pointers, HPACK block-cache replay copies records with 64-bit word loads and
  stores, and repeated identical cached request blocks reuse the memoized
  validation result. `request_stream` callgrind Ir dropped from 17.21M to
  11.39M (-33.8%) and median is 346.8 ns (6.81x nghttp2 / 2.80x hidi);
  `headers_block` is 2.11x / 2.08x. All 9 workloads are >= 1.42x hidi and
  >= 1.74x nghttp2.

- Performance round 4: the Huffman encoder accumulates bits in a 64-bit
  register and writes 4/8-byte chunks directly into a pre-sized `bytes` buffer
  with unchecked table/input reads; the HPACK encoder writes integers, string
  prefixes and literals through a cursor into one pre-sized output buffer
  (dropping the redundant second Huffman pass). `hpack_encode_100` improved
  from 1.26x to 1.79x nghttp2 / 1.88x hidi and `hpack_encode_browser` is
  2.42x / 2.35x. Connection state, stream/event records, cached header-span
  replay, HTTP validators, frame header/payload reads and HPACK integer/string
  decoding now use unchecked `vec`/`str` primitives with geometric span/event
  capacity growth; `request_stream` callgrind Ir dropped from 24.34M to 17.21M
  (~29%) and median is 406.6 ns (4.61x nghttp2 / 1.68x hidi); `headers_block`
  is 1.89x / 1.73x and `huffman_decode` 1.73x / 1.32x. `data_16k` is unchanged
  in structure at 253.3 ns (2.47x nghttp2, 1.03x hidi): both engines sit at the
  32-byte AVX2 unaligned-load floor, and 1.2x hidi still needs 64-byte SIMD,
  aligned loads or a pointer/alignment query primitive. Peak RSS stays ~12.8 MB
  (12.5-12.9 MB across repeats), dominated by retained `huffman_decode` output
  strings.

- Performance round 3: connection request validation caches per-static/per-dynamic
  header classes (name/value checks, pseudo classification, CONNECT/OPTIONS,
  scheme http(s), path regular/asterisk, content-length/host/te) and literal
  Huffman/class entries; header spans use a 4-word source-tagged layout
  (literal body, static table, pinned dynamic store) so indexed static/dynamic
  fields are no longer copied into the connection body, and the decoder
  memoizes the last decoded lazy block keyed by exact input bytes, header-list
  limit and dynamic-table generation. `request_stream` improved to 1.43x hidi
  and 3.86x nghttp2 (from 0.49x hidi); `headers_block` remains 1.58x hidi /
  1.73x nghttp2; peak RSS stayed at ~12.8 MB. `data_16k` uses a 512-byte
  unrolled eight-accumulator SIMD XOR checksum with a shuffle fold, reaching
  2.50x nghttp2 and 1.01x hidi (both engines are at the 32-byte AVX2 unaligned
  load floor; 1.2x hidi needs 64-byte/alignment primitives).
- Performance round 2: HPACK decoder/encoder reuse byte buffers and avoid
  per-header string allocations; static table uses open-addressed exact/name
  hash slots and the dynamic table uses compact order/hash index vectors;
  Huffman encoding uses packed pair tables with in-place string output and
  Huffman decoding uses a 12-bit fast table plus canonical long-code path;
  HTTP validation operates on spans with SIMD fast paths; connection/frame hot
  paths batch event writes and cache stream state. Round-2 medians beat nghttp2
  by 1.24x-2.44x on all workloads and are at or above hidi on 8/9 workloads
  (`request_stream` remains below the reduced-scope hidi harness); peak RSS
  dropped from ~320 MB to ~12.5 MB.
- Makefile toolchain defaults now point at the AnLangCode checkout that provides
  the byte-buffer and unchecked-SIMD primitives used by the optimized paths
  (`ANLANGC`/`ANLANG_STD` remain overridable).
- `huffman_decode` returns an exact-sized decoded string instead of retaining
  the 2x-capacity scratch buffer.

### Fixed

- Per-request C ABI/driver memory leak from immutable-string allocations in
  frame serialization, event header/data views and C API copies; feed buffers
  and serialization/encoding/header scratch are reused (0 KB RSS growth after
  warmup across 100k requests and 1/16/32 KiB bodies).
- Huffman padding longer than 7 bits is rejected with `COMPRESSION_ERROR`
  (h2spec 5.2.1; h2spec 2.6.0 h2c now 146/146).
- Stream hash-table tombstone saturation/duplicate insertion on long-lived
  push/close workloads.

- Connection fast-path HTTP validation now rejects control bytes in header
  values (the block-level control-byte scan result was previously unused),
  matching nghttp2; added a regression test.
- HPACK prefix-integer writing (`hp_enc_int_append_at`) now preserves bytes
  beyond the written prefix instead of zeroing them with an 8-byte store; long
  Huffman string literals (encoded length >= 127) no longer had their first
  payload bytes clobbered by the length prefix. Covered by the driver large
  header/value round-trip tests.
- Server-side trailer HEADERS on an existing request stream are validated with
  the trailer validator rather than the request validator, fixing spurious
  stream PROTOCOL_ERRORs for valid request trailers.
- Locally initiated streams start with the local `SETTINGS_INITIAL_WINDOW_SIZE`
  as their receive window (send window still uses the peer setting), and the
  connection receive window keeps the RFC initial 65535 independently of the
  stream initial-window setting.
