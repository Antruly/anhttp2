# anhttp2 C ABI

anhttp2 ships a C ABI shared library (`build/libanhttp2.so`) for C, C++ and
other runtimes that need HTTP/2 framing, HPACK and the receive-side connection
state machine without embedding the AnLang toolchain. The implementation lives
in [`src/capi.anl`](../src/capi.anl) (`(module anhttp2.capi)`) and exports 88
plain C symbols with the `anhttp2_` prefix. Public declarations are in
[`include/anhttp2.h`](../include/anhttp2.h) (`extern "C"` guards included).

Scope: Linux ELF x86-64 (System V ABI), 64-bit `size_t` / `uint64_t`. The
semantics are the same as the AnLang APIs in `src/hpack.anl`, `src/frame.anl`
and `src/conn.anl`; this layer adds opaque handles, input ownership, caller
buffers and C-friendly event/result accessors. `ldd build/libanhttp2.so`
depends only on `libc.so.6` (the AnLang runtime is linked statically).

## Build and link

```sh
make lib          # anlangc build --shared src/capi.anl -> build/libanhttp2.so
make capi-smoke   # ctypes smoke + CLI differential cross-check (requires build)
make capi-test    # capi-smoke + C11 smoke (tests/capi_c_smoke.c)
make bench-capi   # C ABI microbenchmark on tests/bench/messages.bin
```

With a custom toolchain:

```sh
make lib ANLANGC=/path/to/anlangc ANLANG_STD=/path/to/std
make capi-test CC=clang
```

Link from C or C++:

```sh
cc -std=c11 -Iinclude app.c -Lbuild -lanhttp2 -Wl,-rpath,'$ORIGIN' -o app
```

From Python use `ctypes.CDLL("build/libanhttp2.so")`. The shared library has
no exported dependencies beyond libc; link/load it like any C library.

## Ownership, lifetimes and thread safety

- Decoder, encoder, connection, HPACK result and frame result handles are
  opaque `int64_t` values (`> 0`). Free them with the matching `*_free`
  function; `<= 0` is a no-op. Using a handle after free, freeing twice, or
  passing an arbitrary positive non-handle is undefined behavior.
- Handles are single-threaded objects. The AnLang runtime keeps process-global
  allocation state without a lock; synchronize calls externally with a mutex,
  or isolate runtimes per thread (for example with `dlmopen(LM_ID_NEWLM, ...)`
  or separate `.so` copies). Do not call different handles concurrently unless
  the runtime is isolated; sharing one handle concurrently is never allowed.
- Input pointers are never retained after the call returns, except that
  `anhttp2_conn_feed()` keeps a private copy of its input so event payload
  offsets remain resolvable until the next feed or `anhttp2_conn_free()`.
  Callers may reuse or free their input buffers immediately after any call.
- `anhttp2_frame_parse()` copies the input, `anhttp2_hpack_decode_block()`
  copies the decoded header bytes into the result, and all accessors copy
  strings/payloads into caller buffers. No pointer into AnLang-owned storage is
  returned across the ABI; only opaque integer handles cross the boundary.
- HPACK encoder output is stateful. `anhttp2_hpack_encode_headers()` copies the
  encoded block into the caller buffer and only advances the encoder dynamic
  table when that copy succeeds. A size query or `BUFFER_TOO_SMALL` call encodes
  on a deep clone and discards it, so it never changes encoder state (see
  Buffer semantics).

## Buffer semantics

All copy accessors and encoder/frame builders use the anjson/anhttp1 contract:

- `out_len` must be non-NULL and receives the byte length, excluding the
  optional trailing NUL.
- `out == NULL` with `cap == 0` is a size query. A non-empty value returns
  `ANHTTP2_ERR_BUFFER_TOO_SMALL` with `*out_len` set to the required length (or
  an upper-bound for `anhttp2_hpack_encode_headers()` size queries; see below);
  a zero-length value returns `ANHTTP2_OK` with `*out_len = 0`.
- `out == NULL` with `cap > 0` is `ANHTTP2_ERR_INVALID_ARGUMENT`.
- `cap < len` returns `ANHTTP2_ERR_BUFFER_TOO_SMALL` with `*out_len = len` and
  leaves `out` untouched.
- `cap >= len` writes `len` bytes. If `cap >= len + 1`, a trailing NUL is also
  written at `out[len]` (NUL is not counted in `*out_len`).
- Strings/bytes may contain embedded NUL; always trust `*out_len`.

For `anhttp2_hpack_encode_headers()` the encoder is stateful: a size query
returns the exact length produced on a cloned encoder without touching the live
dynamic table, and a subsequent call with a large enough buffer produces that
block. A `BUFFER_TOO_SMALL` buffer also leaves the live encoder unchanged, so
the same call can be retried with `*out_len` bytes. A successful call copies
the block and commits the new dynamic table state. When `out` is non-NULL and
`cap >=` the encoder's worst-case bound (`4 * body_len + 64 * header_count +
320`) the implementation encodes directly on the live state; otherwise it uses
the clone path.

## Return codes, statuses and error names

Local return codes (`typedef enum anhttp2_rc`):

| Value | Constant | Meaning |
| ---: | --- | --- |
| 0 | `ANHTTP2_OK` | success |
| -1 | `ANHTTP2_ERR_INVALID_ARGUMENT` | bad handle/argument |
| -2 | `ANHTTP2_ERR_NO_MEMORY` | allocation failure |
| -3 | `ANHTTP2_ERR_BUFFER_TOO_SMALL` | caller buffer too small / size query |
| -4 | `ANHTTP2_ERR_NO_HEADER` | header index out of range |
| `-100 - code` | (mapped) | frame builder rejected fields: HTTP/2 error `code` (e.g. `-101` PROTOCOL_ERROR, `-103` FLOW_CONTROL_ERROR, `-106` FRAME_SIZE_ERROR) |
| `-200 - err` | (mapped) | HPACK encoder error `err` (0..7) |

`anhttp2_error_name(code, out, cap, out_len)` names local negative codes and
HTTP/2 error codes `0..13` (`NO_ERROR`, `PROTOCOL_ERROR`, ...,
`HTTP_1_1_REQUIRED`); other values give `"unknown error"`.
`anhttp2_hpack_error_name(code, ...)` names HPACK errors `0..7`:

| Code | Constant | Meaning |
| ---: | --- | --- |
| 0 | `ANHTTP2_HPACK_ERR_NONE` | no error |
| 1 | `ANHTTP2_HPACK_ERR_INTEGER` | invalid prefixed integer / overflow |
| 2 | `ANHTTP2_HPACK_ERR_INDEX` | invalid header index |
| 3 | `ANHTTP2_HPACK_ERR_STRING` | invalid/truncated string literal |
| 4 | `ANHTTP2_HPACK_ERR_HUFFMAN` | invalid Huffman coding/EOS/padding |
| 5 | `ANHTTP2_HPACK_ERR_TABLE_UPDATE` | invalid dynamic table size update |
| 6 | `ANHTTP2_HPACK_ERR_LIST_SIZE` | header list size limit exceeded |
| 7 | `ANHTTP2_HPACK_ERR_SEMANTICS` | reserved by the AnLang decoder result enum |

Frame parse status (`ANHTTP2_FV_*`): `0` incomplete (`need` is bytes required
from the start), `1` complete frame (`consumed = 9 + length`), `2` connection
error (`error_code`), `3` stream error (`error_stream`, `error_code`).
`anhttp2_frame_length()` is 0 for stream-error results (the underlying
`frame_view` does not retain the header length); `anhttp2_frame_consumed()`
still reports `9 + header_length` for a complete stream-error frame.

## Exported symbols

All 88 exported symbols use the `anhttp2_` prefix:

```text
# HPACK and error names (21)
anhttp2_error_name, anhttp2_hpack_decode_block
anhttp2_hpack_decoder_free, anhttp2_hpack_decoder_new
anhttp2_hpack_decoder_set_max_header_list_size, anhttp2_hpack_decoder_set_max_table_size
anhttp2_hpack_decoder_table_bytes, anhttp2_hpack_encode_headers
anhttp2_hpack_encoder_free, anhttp2_hpack_encoder_new
anhttp2_hpack_encoder_set_huffman, anhttp2_hpack_encoder_set_table_size
anhttp2_hpack_encoder_set_table_size_now, anhttp2_hpack_error_name
anhttp2_hpack_result_error, anhttp2_hpack_result_free
anhttp2_hpack_result_header_count, anhttp2_hpack_result_header_name
anhttp2_hpack_result_header_value, anhttp2_hpack_result_status
anhttp2_hpack_result_table_bytes

# Frame parsing/accessors and builders (42)
anhttp2_frame_build, anhttp2_frame_build_continuation
anhttp2_frame_build_data, anhttp2_frame_build_goaway
anhttp2_frame_build_headers, anhttp2_frame_build_ping
anhttp2_frame_build_priority, anhttp2_frame_build_push_promise
anhttp2_frame_build_rst_stream, anhttp2_frame_build_settings
anhttp2_frame_build_unknown, anhttp2_frame_build_window_update
anhttp2_frame_consumed, anhttp2_frame_data
anhttp2_frame_data_len, anhttp2_frame_data_off
anhttp2_frame_dependency, anhttp2_frame_error_code
anhttp2_frame_error_stream, anhttp2_frame_exclusive
anhttp2_frame_flags, anhttp2_frame_has_priority
anhttp2_frame_header_build, anhttp2_frame_last_stream
anhttp2_frame_length, anhttp2_frame_need
anhttp2_frame_pad_len, anhttp2_frame_parse
anhttp2_frame_payload, anhttp2_frame_payload_len
anhttp2_frame_payload_off, anhttp2_frame_ping_opaque
anhttp2_frame_promised_stream, anhttp2_frame_result_free
anhttp2_frame_rst_code, anhttp2_frame_setting_count
anhttp2_frame_setting_id, anhttp2_frame_setting_value
anhttp2_frame_status, anhttp2_frame_stream_id
anhttp2_frame_type, anhttp2_frame_weight

# Connection receive-side state machine and events (25)
anhttp2_conn_begin_stream, anhttp2_conn_event_aux1
anhttp2_conn_event_aux2, anhttp2_conn_event_aux3
anhttp2_conn_event_count, anhttp2_conn_event_data
anhttp2_conn_event_flags, anhttp2_conn_event_header_count
anhttp2_conn_event_header_name, anhttp2_conn_event_header_value
anhttp2_conn_event_len, anhttp2_conn_event_ping_opaque
anhttp2_conn_event_setting_count, anhttp2_conn_event_setting_id
anhttp2_conn_event_setting_value, anhttp2_conn_event_stream
anhttp2_conn_event_type, anhttp2_conn_feed
anhttp2_conn_free, anhttp2_conn_new
anhttp2_conn_peer_window, anhttp2_conn_preface
anhttp2_conn_set_local_settings, anhttp2_conn_stream_state
anhttp2_conn_window_update_local
```
## HPACK

- `anhttp2_hpack_decoder_new(max_table_size)` creates a decoder whose
  `max_table_size` is the maximum dynamic table capacity accepted by table size
  updates (`SETTINGS_HEADER_TABLE_SIZE` limit). `set_max_table_size` applies a
  new limit and evicts entries above it; `set_max_header_list_size` sets the
  header list size accounting limit (name+value+32 per entry).
  `decoder_table_bytes` returns the current dynamic table bytes.
- `anhttp2_hpack_decode_block(dec, data, len)` returns a result handle `> 0`,
  or `0` for invalid arguments/allocation failure. A malformed block is a
  normal result (`status == 1`, `error` 1..7). Header names/values are copied
  into the result and remain valid for all `result_header_*` accessors until
  `anhttp2_hpack_result_free()`. Header offset/count follow the wire order.
  `result_table_bytes` reports the decoder dynamic table size after the call
  (meaningful on success). The dynamic table state is updated on the decoder
  even when a block fails part-way, matching the AnLang decoder.
- Decoder representations: indexed, literal incremental indexing, without
  indexing (`0000`) and never indexed (`0001`) all decode; only incremental
  indexing inserts into the dynamic table. Multiple table size updates at block
  start are accepted; updates above the configured maximum or after a header
  are rejected with `ANHTTP2_HPACK_ERR_TABLE_UPDATE`. Huffman EOS and final
  padding validation are strict (`ANHTTP2_HPACK_ERR_HUFFMAN`).
- `anhttp2_hpack_encoder_new(max_table_size)` creates an encoder.
  `set_table_size(n)` changes the dynamic table limit and emits the required
  size update(s) at the start of the next block; `set_table_size_now(n)`
  changes the limit without emitting an update (for an already-negotiated
  limit); `set_huffman(enc, bool)` toggles Huffman coding for string literals
  (default enabled). Initial `max_table_size != 4096` schedules an initial size
  update, matching `hpack_enc_new`.
- `anhttp2_header` records in `anhttp2_hpack_encode_headers(enc, headers, count,
  out, cap, out_len)` use the x86-64 System V layout verified by the C smoke
  test (`sizeof == 40`): `name`, `name_len`, `value`, `value_len`, `flags`,
  `reserved`. `flags` bit 0 is `ANHTTP2_HEADER_NEVER_INDEX` (sensitive, literal
  never indexed `0001`, not inserted into the dynamic table) and bit 1 is
  `ANHTTP2_HEADER_NO_INDEX` (literal without indexing `0000`, not inserted);
  other bits are rejected. When both bits are set, never-indexed takes
  precedence. `flags == 0` uses the default encoder policy (indexed exact match
  when available; incremental indexing when the entry fits, otherwise without
  indexing). The flags path uses the additive AnLang API
  `hpack_enc_encode_flags(h, body, spans, flags)`; the existing
  `hpack_enc_encode` path and its semantics are unchanged.

## Frame parsing and building

`anhttp2_frame_parse(data, len, max_frame_size, role)` copies at most one frame
from `data[0..len)`. `role` is the **receiver** role (`0` client, `1` server),
matching `frame_parse_role`. Result fields are exposed by scalar accessors:

- status/need/error code/error stream; frame header type, flags, stream id,
  length; `consumed`;
- payload span (`payload_off/len`, includes padding/priority prefix) and
  frame-specific data span (`data_off/len`: DATA data, HEADERS/PUSH_PROMISE
  fragment, GOAWAY debug data, CONTINUATION/unknown payload, empty DATA
  session payload);
- padding length, priority fields (`has_priority`, `exclusive`, `dependency`,
  `weight`), RST error code (`rst_code`), GOAWAY `last_stream` and error code,
  PUSH_PROMISE `promised_stream`, PING `ping_opaque`, SETTINGS `setting_count`
  and `setting_id/value(frame, idx)` (big-endian payload parse).
- `anhttp2_frame_payload` and `anhttp2_frame_data` copy the corresponding span
  from the result's private input copy using the buffer semantics.

Supported frames: DATA, HEADERS, PRIORITY, RST_STREAM, SETTINGS, PUSH_PROMISE,
PING, GOAWAY, WINDOW_UPDATE, CONTINUATION and unknown frame types, with
connection vs stream error classification identical to `frame_parse_role`.
Incomplete input reports `status == 0` and `need` (the full frame size once the
9-byte header is available, or 9 bytes when the header itself is incomplete).

Builders:

- `anhttp2_frame_header_build(length, type, flags, stream, out, cap, out_len)`
  writes only the 9-byte header; out-of-range fields return `-101`
  (PROTOCOL_ERROR).
- `anhttp2_frame_build(type, flags, stream, payload, payload_len, out, cap,
  out_len)` builds a raw frame for any type `0..255`, flags `0..255`, stream id
  `<= 2^31-1`, payload length `<= 2^24-1` (does not apply per-type semantics).
- Typed builders validate and serialize with the same serializers as
  `frame_ser_*`: `build_data`, `build_headers`, `build_priority`,
  `build_rst_stream`, `build_settings`, `build_push_promise`, `build_ping`,
  `build_goaway`, `build_window_update`, `build_continuation`,
  `build_unknown` (types `>= 9`; generic builder covers raw standard types).
  `build_settings` accepts a raw 6-byte-per-setting payload and a receiver
  `role` for SETTINGS value validation; `max_frame_size` arguments enforce the
  per-frame limit and reject oversized frames with `-106`
  (FRAME_SIZE_ERROR). `build_settings` and all other serializer failures map
  the HTTP/2 error code to `-100 - code`; invalid arguments return local
  codes. Buffer semantics apply (size query returns `-3` with required length,
  `out == NULL && cap > 0` returns `-1`).

## Connection (receive-side state machine)

`anhttp2_conn_new(role, max_frame_size, max_header_list_size,
max_concurrent_streams, initial_window_size)` validates the limits
(`max_frame_size` in `[16384, 16777215]`, header list/concurrent limits
`<= 2^32-1`, initial window `<= 2^31-1`) and returns a connection handle `> 0`
or `0`. `role` is `0` client / `1` server. `conn_set_local_settings` updates
receiver limits before feeding. `conn_preface` copies the 24-byte client
connection preface (`PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n`).

`anhttp2_conn_feed(conn, data, len, consumed_out, error_code_out,
stream_id_out)` copies input, feeds it incrementally and returns
`ANHTTP2_FEED_OK` (`0`), `ANHTTP2_FEED_MORE` (`1`, defined for parity with the
model; the current state machine returns OK for partial input) or
`ANHTTP2_FEED_CONN_ERROR` (`2`), or a negative local error for invalid
arguments/allocation failure. Optional output pointers receive the consumed
count, error code and error stream id. Events are cleared at the start of each
feed; consume them before the next feed. A connection error is sticky: later
feeds return `ANHTTP2_FEED_CONN_ERROR` with the stored code 1..13 (e.g.
PROTOCOL_ERROR, FLOW_CONTROL_ERROR, COMPRESSION_ERROR). Server connections
require the client preface incrementally across feeds; the first frame (and the
first frame for a client) must be a non-ACK SETTINGS frame. The state machine
applies received SETTINGS, CONTINUATION sequencing, stream id/parity/state
rules, flow-control windows, MAX_CONCURRENT_STREAMS, MAX_HEADER_LIST_SIZE,
PING/GOAWAY/RST_STREAM/PRIORITY, and HTTP semantic validation; HPACK decode
errors are connection COMPRESSION_ERROR, semantic/stream errors are stream
PROTOCOL_ERROR/REFUSED_STREAM/STREAM_CLOSED/FLOW_CONTROL_ERROR events.

Events (`ANHTTP2_EV_*`, values 1..11 match `src/model.anl`):

| Type | Event | Accessors / aux fields |
| ---: | --- | --- |
| 1 | `DATA` | `event_data` = payload; `event_stream`, `event_flags` (END_STREAM) |
| 2 | `HEADERS` | `event_header_count/name/value`, `event_stream`, `event_flags` |
| 3 | `PRIORITY` | `event_stream`, `aux1` exclusive, `aux2` dependency, `aux3` weight |
| 4 | `RST_STREAM` | `event_stream`, `aux1` error code; stream removed |
| 5 | `SETTINGS` | `event_flags` (ACK), `event_setting_count/id/value`, `aux1` count |
| 6 | `PUSH_PROMISE` | headers accessors, `event_stream` parent, `aux1` promised stream |
| 7 | `PING` | `event_flags` (ACK), `event_ping_opaque` |
| 8 | `GOAWAY` | `aux1` last stream id, `aux2` error code, `event_data` debug |
| 9 | `WINDOW_UPDATE` | `event_stream` (0 connection), `aux1` increment |
| 10 | `UNKNOWN` | `aux1` frame type, `event_stream`, `event_flags`, `event_data` payload |
| 11 | `STREAM_ERROR` | `event_stream`, `aux1` error code; stream removed |

`event_data` copies DATA/GOAWAY debug/unknown payloads; `event_header_name/value`
copy decoded headers (or return `ANHTTP2_ERR_NO_HEADER` for an out-of-range
index). Header event names/values resolve across static table, dynamic table
and literal body sources inside the connection; accessors copy immediately, so
callers never hold a view. `event_type` returns `-1` for an invalid handle or
event index.

Other connection helpers: `conn_event_*` invalid-index accessors return `0`;
`conn_stream_state(conn, stream)` returns `ANHTTP2_ST_*` (`0..6`) or `-1` for an
unknown/removed stream; `conn_peer_window(conn, stream)` returns the current
peer send window (`i64`; connection window for stream 0; initial value is the
configured initial window, updated by received WINDOW_UPDATE and SETTINGS);
`conn_begin_stream(conn)` opens a local stream id (client 1,3,5..., server
2,4,6...) and returns `0` when the peer's MAX_CONCURRENT_STREAMS limit is
reached or the connection is in error; `conn_window_update_local(conn, stream,
increment)` accounts for a WINDOW_UPDATE this endpoint will send (`0` success,
`-1` invalid stream/increment/overflow).

Limitations of the underlying state machine exposed here:

- Events are receive-side only. There is no automatic emission of SETTINGS ACK,
  PING ACK, WINDOW_UPDATE, GOAWAY or RST_STREAM; the caller builds them with
  the frame builders and feeds peer responses back.
- There is no explicit `stream_close` event type: RST_STREAM and STREAM_ERROR
  remove a stream, and remote END_STREAM transitions stream state to
  half-closed(remote) (or removes a half-closed(local) stream). Poll
  `conn_stream_state()` for the resulting state.
- The connection's internal HPACK decoder table is independent of a C
  `anhttp2_hpack_encoder`/`decoder` handle used for outgoing/incoming frames by
  the caller. The caller is responsible for negotiating and applying local
  header table limits (`conn_set_local_settings` updates the connection's
  decoder list size; `set_table_size`/`set_max_table_size` on HPACK handles are
  separate).
- Received SETTINGS are reflected in connection limits/windows, but outgoing
  encoder settings (when to emit table size updates or SETTINGS ACKs) are the
  caller's responsibility.
- No send-side stream state transitions: calling `conn_begin_stream` opens the
  local stream, but sending HEADERS/DATA/END_STREAM through the frame builders
  does not update the connection's local half; server response stream handling
  and local stream closure are not available through `conn.anl`.

## Thread safety and integration notes (libuvcpp / HttpArena)

The C ABI is prepared for replacing nghttp2 on the HTTP/2 framing/HPACK layer
in a C++ consumer, but this task only adds the ABI and tests; it does not change
libuvcpp/HttpArena. Covered pieces: HPACK encode/decode with table size updates
and sensitive/never-index flags; parse/build for all standard and unknown
frames; receive-side connection/stream state machine with SETTINGS,
CONTINUATION, GOAWAY, PING, RST_STREAM, WINDOW_UPDATE, flow control and HTTP
semantic validation; header/data/settings/ping/goaway/stream-error events;
caller-buffer copy semantics and error names.

Known gaps to close in a later libuvcpp integration:

1. **No outgoing byte queue/poll API.** There is no send-side state machine or
   automatic write buffer. A C++ layer must serialize frames itself (frame
   builders + `conn_preface`) and maintain its own send-side stream/flow-control
   state. Automatic SETTINGS/PING ACKs, WINDOW_UPDATE replenishment, GOAWAY and
   RST_STREAM submission, and request/response submission helpers are not
   exported.
2. **Receive-only connection state.** `conn.anl` does not track local
   END_STREAM transitions or server response stream state; `conn_begin_stream`
   only allocates a local stream id and local window bookkeeping. Request and
   response lifecycle helpers (nghttp2-style `submit_request`,
   `submit_response`, stream user-data callbacks) would need a new state or
   send module.
3. **Shared HPACK/connection state.** Connection events decode using the
   connection's internal decoder; outgoing headers must use a separate C
   encoder handle and the caller must synchronize negotiated
   `SETTINGS_HEADER_TABLE_SIZE` and `MAX_HEADER_LIST_SIZE`. There is no single
   session handle exposing both encoder and decoder state.
4. **No stream-close event and no error-reset API.** Stream closure is observed
   via stream state / RST_STREAM / STREAM_ERROR events; there is no per-stream
   close callback or explicit local reset/goaway request API.
5. **Copy and allocation overhead.** Every parse/decode/feed copies inputs and
   allocates result carriers; header accessors copy names/values into caller
   buffers. The C ABI microbenchmark (`docs/BENCHMARKS.md`) quantifies this
   against the zero-copy AnLang API. A zero-copy ABI would need explicit input
   pinning/lifetime or caller-owned work buffers.
6. **HTTP/2 features inherited from `conn.anl`** (see
   [COMPLIANCE.md](COMPLIANCE.md)): no RFC 9218 PRIORITY header handling,
   informational 1xx response sequencing, cookie splitting/coalescing, or
   `:protocol` setting validation against the received SETTINGS value.

## Microbenchmark

`make bench-capi` compiles `tests/bench/bench_capi.c` and runs
`tests/bench/bench_capi.py` on `tests/bench/messages.bin` (same message bundle
as the five-column benchmark). It measures C ABI ns/op and Callgrind Ir/op with
header/payload copies and result handles included; this is a C ABI
microbenchmark, **not** an HttpArena end-to-end result. Results and methodology
are recorded in [BENCHMARKS.md](BENCHMARKS.md) (`C ABI microbenchmark`).
