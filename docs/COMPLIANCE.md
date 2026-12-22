# Compliance

anhttp2 implements the HTTP/2 framing layer of RFC 9113, HPACK (RFC 7541) and
the HTTP message semantic checks of RFC 9113 section 8. The functional authority
is nghttp2 1.72.0 (`nghttp2_frame.c`, `nghttp2_hd.c`, `nghttp2_http.c`,
`nghttp2_session.c`). Frame parsing is additionally cross-checked against
verilith-h2 0.1.0, and HPACK/frame paths against hidi + hpack 1.2.2.

## Frame layer (RFC 9113 sections 4-6)

Implemented for both parse and serialise:

- 9-byte frame header: 24-bit length, type, flags, reserved bit ignored, 31-bit
  stream id; length above `SETTINGS_MAX_FRAME_SIZE` reports a connection
  `FRAME_SIZE_ERROR` from the header alone; incomplete input reports the total
  bytes required.
- DATA: stream 0 is a connection `PROTOCOL_ERROR`; PADDED requires a pad-length
  byte and `pad_length <= payload_len - 1`, otherwise connection
  `PROTOCOL_ERROR` (nghttp2 order); padding is excluded from the data span.
- HEADERS: PADDED and PRIORITY prefixes; insufficient priority bytes are
  `FRAME_SIZE_ERROR`; padding plus priority overflowing the payload is
  `PROTOCOL_ERROR`; self-dependency is a stream `PROTOCOL_ERROR` (RFC 9113
  5.3.1).
- PRIORITY: stream 0 is connection `PROTOCOL_ERROR`; length != 5 is a stream
  `FRAME_SIZE_ERROR`; self-dependency is a stream `PROTOCOL_ERROR`.
- RST_STREAM: stream 0 is connection `PROTOCOL_ERROR`; length != 4 is
  connection `FRAME_SIZE_ERROR`.
- SETTINGS: stream != 0 is connection `PROTOCOL_ERROR`; length multiple of 6;
  ACK with payload is `FRAME_SIZE_ERROR`; value validation:
  `ENABLE_PUSH` 0/1 (and a server MUST NOT send 1, checked with receiver role),
  `INITIAL_WINDOW_SIZE <= 2^31-1` (`FLOW_CONTROL_ERROR`),
  `MAX_FRAME_SIZE` in `[16384, 16777215]` (`PROTOCOL_ERROR`),
  `ENABLE_CONNECT_PROTOCOL` and `NO_RFC7540_PRIORITIES` 0/1; unknown
  identifiers are retained/ignored.
- PUSH_PROMISE: padding checks matching nghttp2; promised stream id != 0;
  reserved bit masked.
- PING: stream 0 and length 8, otherwise connection errors; ACK flag preserved.
- GOAWAY: stream 0 and length >= 8; last-stream-id reserved bit masked; debug
  data span.
- WINDOW_UPDATE: length 4; increment 0 is connection `PROTOCOL_ERROR` on stream
  0 and stream `PROTOCOL_ERROR` on a non-zero stream; reserved bit masked.
- CONTINUATION: stream 0 is connection `PROTOCOL_ERROR`; sequencing is enforced
  by `conn.anl`: only CONTINUATION on the same stream may follow HEADERS or
  PUSH_PROMISE without END_HEADERS; any other frame (including unknown frames)
  is a connection `PROTOCOL_ERROR`, as is CONTINUATION without a pending header
  block.
- Unknown frame types are parsed with their header/data span and skipped by the
  connection.
- Serialisers round-trip all of the above, validate field ranges and enforce the
  caller's maximum frame size.

### Differential results (frame corpus)

`tests/diff_test.py` generates 2464 frame cases (edge cases, truncations,
random frames, mutations, random buffers):

- against verilith-h2: 2448 exact matches, 0 unexpected mismatches, 16
  whitelisted differences:
  - 12 cases: padded frames (DATA/HEADERS/PUSH_PROMISE) whose payload is too
    short for the padding/priority structure. nghttp2 and anhttp2 report a
    connection `PROTOCOL_ERROR` (RFC 9113 6.1 / 6.2 / 6.6 padding rules);
    verilith-h2 reports `FRAME_SIZE_ERROR`.
  - 4 cases: HEADERS/PRIORITY self-dependency. RFC 9113 5.3.1 requires a stream
    `PROTOCOL_ERROR`; anhttp2 (like nghttp2) reports it, while verilith-h2's
    frame parser returns the frame and leaves the dependency check to the
    session.
- against hidi h2protocol: 467 complete-frame header cases exact, and 406
  RST_STREAM/PING/GOAWAY/WINDOW_UPDATE validation cases exact (0 mismatches).
  DATA/HEADERS/SETTINGS value/HTTP validation beyond header+frame layout is not
  part of hidi's standalone `h2protocol` parse helpers used here, so those are
  covered by verilith-h2 and nghttp2 HPACK/session checks instead.

## HPACK (RFC 7541)

Implemented: 4/5/6/7-bit prefixed integers with overflow rejection; literal
strings (raw and Huffman); static table (61 entries); dynamic table FIFO with
32-byte per-entry overhead, eviction, size changes; dynamic table size update
only at block start, multiple updates allowed, value above the configured
maximum rejected; indexed, incremental indexing, without indexing and never
indexed representations; header list size accounting (name+value+32) against a
configured limit; Huffman decoder with EOS-symbol detection and final padding
<= 7 one bits; Huffman encoder selecting Huffman only when shorter (with an API
toggle for tests); all errors classified as COMPRESSION_ERROR for the
connection.

### Differential results (HPACK)

Corpus: RFC 7541 Appendix C blocks, table-size update/invalid blocks, 600
random valid header blocks produced by the encoder, 700 random raw blocks and
400 mutations (1717 cases total), comparing verdict, decoded header list and
dynamic table size in bytes:

- nghttp2 1.72.0 (public `nghttp2_hd_inflate_hd3` / `nghttp2_hd_inflate_end_headers`):
  **1717/1717 match**.
- hidi + hpack 1.2.2 (`hpack::decoder`): **1714/1717 match**; the 3 differences
  are malformed blocks where hpack 1.2.2 accepts a dynamic table size update
  after header representations or otherwise lenient coding; anhttp2 and
  nghttp2 reject them per RFC 7541 3.1/4.2.
- Encoder round-trip: 600/600 random header lists encoded by anhttp2 decode
  identically through nghttp2 and hidi.
- RFC 7541 Appendix C.1-C.4 byte-exact encode/decode assertions live in
  `tests/logic_test.anl` and `tests/rfc_test.py` (C.3/C.4 response sequences
  with 256-byte dynamic table eviction); `tests/rfc_test.py` also covers
  multiple dynamic table size updates at block start and rejection of updates
  after headers / above the maximum (labelled C.5/C.6 there), and
  `tests/split_test.py` covers HEADERS+CONTINUATION assembly.

## HTTP semantic validation (RFC 9113 section 8)

`src/http.anl` mirrors the checks in `nghttp2_http.c`:

- header value validity (no NUL/CR/LF/control except HTAB, no leading/trailing
  SP/HTAB); header name lowercase token characters; empty name rejected;
- pseudo-headers must precede regular headers; duplicates rejected; request
  pseudos `:method`, `:scheme`, `:path`, `:authority` and optional `:protocol`;
  response pseudo `:status` (3 digits, 100-999, 101 rejected like nghttp2);
  unknown pseudo-headers rejected;
- method/scheme/path/authority syntax checks; CONNECT rules (no `:scheme` /
  `:path` unless extended CONNECT with `:protocol` is enabled); `:authority` or
  `host` required; `http`/`https` paths start with `/` except `OPTIONS *`;
- connection-specific headers `connection`, `keep-alive`, `proxy-connection`,
  `transfer-encoding`, `upgrade` rejected; `te` must equal `trailers`
  (case-insensitive);
- `content-length` decimal-only, single occurrence, INT64_MAX bound; duplicate
  or invalid content-length rejected;
- trailers reject pseudo-headers and require END_STREAM on the connection path;
- connection enforces content-length totals against DATA lengths and at remote
  END_STREAM.

HTTP/2 feature updates and remaining limits:

- `:protocol` is validated as a non-empty HTTP token and enabled only when the
  local connection advertised `SETTINGS_ENABLE_CONNECT_PROTOCOL=1`; the client
  driver requires the peer's setting 8 before submitting a request with
  `:protocol`. The receiver accepts extended CONNECT (`CONNECT` + `:scheme` +
  `:path` + `:authority` + `:protocol`) when enabled; no separate WebSocket
  handshake state machine is stored beyond the CONNECT stream semantics.
- Informational 1xx response HEADERS keep the stream open, are surfaced with
  event `aux1=1`, do not count as final headers/trailers, and reject
  `END_STREAM`; the following final response is validated normally.
- Duplicate regular headers and multiple `cookie` lines are accepted and
  preserved individually in order by default (no automatic split/coalescing);
  opt-in `ANHTTP2_OPT_SPLIT_COOKIE` splits send-side `cookie` values at `;`
  boundaries (leading SP/HTAB trimmed, empty segments skipped) per RFC 9113
  §8.2.3; duplicate pseudo-headers and duplicate/invalid `content-length`
  remain rejected.
- RFC 9218 `priority` header values and PRIORITY_UPDATE payloads are parsed by
  `anhttp2_priority_parse` / exposed through PRIORITY_UPDATE events. The
  driver's blocked-DATA queue uses a simplified urgency scheduler:
  `anhttp2_conn_set_stream_priority` sets urgency 0..7 (default 3) and
  incremental 0/1 (default 0); lower urgency is serialized first,
  non-incremental precedes incremental at equal urgency, and ties rotate by
  last-served sequence (round-robin). RFC 7540 PRIORITY frames are still
  parsed/emitted as metadata only: no dependency tree or weight scheduler is
  implemented.
- Send-side header submission checks syntax/order/list size, `:protocol` gating
  and padding, but does not re-run full request pseudo-header/content-length
  validation; receive-side validation remains authoritative.

## Connection and stream state machine

`src/conn.anl` implements the sans-IO receive side:

- server connection preface checking incrementally across feeds; the first
  frame after the preface (and the first frame for a client) must be a non-ACK
  SETTINGS frame;
- stream states (idle/open/half-closed local/half-closed remote/reserved),
  stream-id parity and monotonicity, `REFUSED_STREAM` when
  `MAX_CONCURRENT_STREAMS` would be exceeded, `STREAM_CLOSED` for frames on
  closed or half-closed(remote) streams;
- SETTINGS application: `INITIAL_WINDOW_SIZE` delta adjusts all active stream
  send windows and overflow above 2^31-1 is a connection `FLOW_CONTROL_ERROR`;
  `MAX_FRAME_SIZE`, `MAX_CONCURRENT_STREAMS`, `MAX_HEADER_LIST_SIZE` affect
  outbound/peer policy; `HEADER_TABLE_SIZE` is parsed and validated (the
  connection is receive-only, so it is not applied to an encoder);
- connection and stream receive windows decrement on DATA payload length
  (including padding), overflow reports connection or stream
  `FLOW_CONTROL_ERROR`; WINDOW_UPDATE increments and 2^31-1 overflow checks;
  `conn_window_update_local` lets the application replenish receive windows;
- PING, GOAWAY, RST_STREAM, PRIORITY events; RST_STREAM/WINDOW_UPDATE on idle
  streams are connection `PROTOCOL_ERROR`;
- incremental input buffering (`conn_feed`) with split invariance, internal
  pinning for frames completed across feed boundaries, zero-copy spans into the
  caller's buffer for DATA/unknown-frame payloads, and decoded header accessors
  (`conn_ev_hdr_*`).

Known differences from nghttp2's session layer and supported scope:

- nghttp2 occasionally escalates a stream-level condition (for example DATA on a
  half-closed(remote) stream) to connection termination; anhttp2 emits a stream
  error event and keeps the connection alive per RFC 9113 5.1. HEADERS on a
  stream closed by END_STREAM is a connection `STREAM_CLOSED` error, HEADERS on
  a RST-closed stream is a stream `STREAM_CLOSED` error, and a never-opened
  lower peer stream id is connection `PROTOCOL_ERROR`, using a bounded
  64-entry recent-closed ring.
- Header blocks are buffered until END_HEADERS before HPACK decoding, so a
  header block is decoded atomically rather than incrementally partially.
- The bidirectional sans-IO driver (`src/conn.anl` + C ABI) queues HEADERS/
  CONTINUATION, flow-controlled DATA (including optional PADDING), SETTINGS,
  PING, WINDOW_UPDATE, RST_STREAM, GOAWAY, PRIORITY, PUSH_PROMISE and extension
  frames (ALTSVC/ORIGIN/PRIORITY_UPDATE), with automatic SETTINGS/PING ACKs,
  WINDOW_UPDATE replenishment, GOAWAY on connection error, graceful shutdown
  notice/final GOAWAY drain tracking and a sans-IO SETTINGS ACK timeout clock.
- Server push submission creates reserved(local) promised streams, sends
  PUSH_PROMISE (with CONTINUATION splitting) and allows response/data on the
  promised stream until closed; receiving PUSH_PROMISE is rejected when local
  ENABLE_PUSH=0. Peer `ENABLE_PUSH=0` refuses send-side push.
- Outbound DATA padding is charged to connection/stream send windows as the
  full padded frame payload; received DATA deducts the full padded length while
  events expose only the unpadded data span. HEADERS padding applies to the
  first HEADERS frame only.
- Extension frames: ALTSVC (0x0a), ORIGIN (0x0c) and PRIORITY_UPDATE (0x10) are
  validated, surfaced as typed events (raw payload in `event_data`, field
  metadata in aux1/aux2) and can be submitted; malformed ALTSVC/ORIGIN/
  PRIORITY_UPDATE payloads return connection errors. Unknown frames still
  surface as UNKNOWN events. RFC 9218 Priority field parsing and simplified
  urgency/incremental scheduling are provided (`anhttp2_priority_parse`,
  `anhttp2_conn_set_stream_priority`); there is no RFC 7540 weighted dependency
  scheduler.
- Stream user_data and opt-in STREAM_CLOSE events (`ANHTTP2_OPT_STREAM_CLOSE_
  EVENTS`) are exposed through the C ABI; there is no C callback function
  pointer API (explicit event pull + batched `anhttp2_event` reads + borrowed
  views instead). Received stream errors emit `STREAM_ERROR` events and queue
  RST_STREAM with the event's code when opt-in `ANHTTP2_AUTO_RST_STREAM` is set
  (default auto mask 15 keeps manual RST_STREAM handling).
- Content-length mismatch and HTTP semantic errors are reported as stream
  `PROTOCOL_ERROR` events, matching nghttp2's `NGHTTP2_ERR_HTTP_HEADER` mapping.

## h2spec 2.6.0

`h2spec 2.6.0` was run against a minimal h2c server harness
(`tests/h2spec_server.py`) that embeds the anhttp2 C ABI driver: it feeds
received bytes through `anhttp2_conn_feed`, answers valid requests with 200
HEADERS + "success" DATA, forwards auto SETTINGS/PING/WINDOW_UPDATE/GOAWAY
output, and encodes RST_STREAM for received stream-error events. This is a
library-driven h2c harness (no TLS, no libuvcpp/HttpArena adapter):

```
146 tests, 146 passed, 0 skipped, 0 failed
```

The previously reported `HPACK 5.2.1` Huffman padding >7-bit failure is fixed
and covered by `tests/logic_test.anl` (`huff-decode ff`, `1c64ff` and HPACK
block `0081ff00` must fail with `hp_err_huffman`).

Round-9 performance work kept the functional output unchanged: the internal
HPACK dynamic-table name hash was strengthened (the generated static lookup
slot tables were rebuilt consistently; wire bytes are unchanged), Huffman
decode uses the same split 14-bit table with a branchless two-symbol store
(padding/validation unchanged), and the C ABI/connection caches replay only
exact matches (wire block or raw header bytes + flags + option + encoder/
decoder generation + list limit). A regression in pending-DATA flushing with
negative peer `SETTINGS_INITIAL_WINDOW_SIZE` was caught by h2spec 6.9.2 and
fixed by retaining signed stream-window comparison; a ctypes regression test
now checks that pending DATA stays blocked while the window is negative and is
emitted after a WINDOW_UPDATE. h2spec 2.6.0 h2c remains 146/146 and the full
differential/fuzz suites report 0 unexpected differences.

## Repository validation summary

- `build/logic_test`: RFC 7541 Appendix C encode/decode, frame round trips,
  HTTP semantics, connection events/errors/split behaviour.
- `tests/rfc_test.py`: byte-exact RFC vectors and Huffman decode/encode.
- `tests/diff_test.py`: frame vs verilith-h2 (2464), frame vs hidi (467 header +
  406 validation), HPACK vs nghttp2 (1717) and hidi (1714; 3 known malformed
  Huffman leniency differences), encoder round-trip (600).
- `tests/split_test.py`: 9 connection corpus inputs across every single split
  boundary plus byte-by-byte feeding (744 split feeds).
- `tests/fuzz_test.py`: 301 random connection streams split-equivalence, 1500
  random HPACK blocks, 600 Huffman round-trips, 800 random Huffman inputs.
- `tests/capi_feature_smoke.py` / `tests/capi_c_feature_smoke.c`: 688 + 18 checks
  for extended CONNECT, push, padding/flow control, 1xx/cookies/duplicates,
  GOAWAY drain, SETTINGS timeout, extension frames, RFC 9218 parsing and
  urgency/incremental/fairness scheduling, AUTO_RST_STREAM, opt-in cookie
  splitting, stream close/user_data, borrowed views and batch event reads.
- `tests/capi_driver_smoke.py` (ctypes, 9,114 checks) / `tests/capi_c_driver_smoke.c`
  (63 checks): driver flows plus cache invalidation (in-place header mutation,
  repeated-block reuse, changed block) and negative-window pending-DATA
  blocking/resume regression.
- `make capi-leak-test`: 0 KB RSS growth after warmup for 0/1 KiB/16 KiB bodies
  and 100k 1-byte request cycles (previous repro: linear ~312 B/request headers
  only and ~20 KiB/request for 16 KiB bodies; 100k requests 3.6→41.5 MiB).
- `make h2spec-test` (with `H2SPEC=/path/to/h2spec`): h2spec 2.6.0 h2c
  146/146 against the library-driven server harness.
- `make bench-flow`: alternating full-flow request/response, 1 KiB body, small
  window, 32 KiB stream, push promise and RST close benchmarks against nghttp2
  sessions (results in `docs/BENCHMARKS.md`).
