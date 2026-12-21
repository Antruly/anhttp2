# anhttp2 C ABI

anhttp2 ships a C ABI shared library (`build/libanhttp2.so`) for C, C++ and
other runtimes that need HTTP/2 framing, HPACK and a full sans-IO
connection driver (receive-side events plus outgoing queue, HPACK encoder,
stream/flow-control state and automatic ACKs) without embedding the AnLang
toolchain. The implementation lives in
[`src/capi.anl`](../src/capi.anl) (`(module anhttp2.capi)`) and exports 115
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
make capi-test    # capi-smoke + capi-driver-test + C11 smoke
make capi-driver-test  # driver ctypes smoke + C11 driver smoke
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

All 115 exported symbols use the `anhttp2_` prefix:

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

# Bidirectional connection driver (27)
anhttp2_conn_error_code, anhttp2_conn_get_auto
anhttp2_conn_last_error, anhttp2_conn_local_setting
anhttp2_conn_local_window, anhttp2_conn_outgoing_len
anhttp2_conn_peer_setting, anhttp2_conn_poll
anhttp2_conn_queue_preface, anhttp2_conn_set_auto
anhttp2_conn_set_local_settings_ex, anhttp2_conn_settings_frames_acked
anhttp2_conn_settings_frames_sent, anhttp2_conn_start
anhttp2_conn_state_flags, anhttp2_conn_submit_data
anhttp2_conn_submit_goaway, anhttp2_conn_submit_headers
anhttp2_conn_submit_local_settings, anhttp2_conn_submit_ping
anhttp2_conn_submit_priority, anhttp2_conn_submit_request
anhttp2_conn_submit_response, anhttp2_conn_submit_rst_stream
anhttp2_conn_submit_settings, anhttp2_conn_submit_settings_ack
anhttp2_conn_submit_window_update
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
unknown/removed/closed stream; `conn_peer_window(conn, stream)` returns the
current peer send window (`i64`; connection window for stream 0, initial 65535;
stream send window starts at the peer's `SETTINGS_INITIAL_WINDOW_SIZE`, default
65535; updated by received WINDOW_UPDATE and SETTINGS);
`conn_begin_stream(conn)` opens a local stream id (client 1,3,5..., server
2,4,6...) with local receive window from local `SETTINGS_INITIAL_WINDOW_SIZE`
and returns `0` when the peer's MAX_CONCURRENT_STREAMS limit is reached, GOAWAY
was exchanged, or the connection is in error; `conn_window_update_local(conn,
stream, increment)` accounts for a WINDOW_UPDATE this endpoint will send (`0`
success, `-1` invalid stream/increment/overflow).

## Bidirectional connection driver

The same `anhttp2_conn` handle now owns a complete sans-IO driver: shared HPACK
encoder, ordered outgoing queue, per-stream pending HEADERS/DATA, local setting
tracking, peer setting tracking, local/remote stream state, and automatic ACK /
flow-control policy. Existing receive-only callers remain compatible; automatic
output is queued and only becomes visible through `poll`/`outgoing_len`.
Incoming `DATA`/`HEADERS`/`SETTINGS`/`PING`/`GOAWAY`/`RST_STREAM`/`WINDOW_UPDATE`
events keep their existing semantics and `anhttp2_conn_feed()` return values.

### Roles, settings, handshake and negotiation tracking

- `anhttp2_conn_set_local_settings_ex(conn, header_table_size, enable_push,
  max_concurrent_streams, initial_window_size, max_frame_size,
  max_header_list_size)` configures all six local settings (RFC defaults:
  `HEADER_TABLE_SIZE=4096`, `ENABLE_PUSH=1`, `MAX_CONCURRENT_STREAMS=2^32-1`,
  `INITIAL_WINDOW_SIZE=65535`, `MAX_FRAME_SIZE=16384`,
  `MAX_HEADER_LIST_SIZE=2^32-1`). It updates the connection limits and the
  decoder's dynamic-table/list-size limits. The legacy
  `anhttp2_conn_set_local_settings()` keeps working and preserves the current
  local header-table and enable-push values.
- `anhttp2_conn_local_setting(conn, id)` / `anhttp2_conn_peer_setting(conn, id)`
  read current values for ids `1..6`, `8` (`ENABLE_CONNECT_PROTOCOL`) and `9`
  (`NO_RFC7540_PRIORITIES`); unknown ids return `0`, invalid handles return
  `0`. Peer values are stored when non-ACK SETTINGS are applied, including
  `INITIAL_WINDOW_SIZE` adjustments to existing stream send windows and
  `HEADER_TABLE_SIZE` updates to the lazy encoder.
- `anhttp2_conn_start(conn)` is an idempotent convenience: client role queues
  the 24-byte client connection preface followed by its local SETTINGS; server
  role queues only local SETTINGS (server connection preface is just SETTINGS).
  `anhttp2_conn_queue_preface(conn)` queues only the client preface (idempotent,
  rejected on server). `anhttp2_conn_submit_local_settings(conn)` queues the
  current six local values at any time. `anhttp2_conn_submit_settings(conn,
  const anhttp2_setting *settings, count)` accepts explicit records (`id`,
  `reserved`, `value`; `sizeof == 16`, offsets 0/4/8), validates RFC value
  ranges, applies recognized local setting values (updating decoder/limits),
  and splits frames to the peer's `MAX_FRAME_SIZE`.
- `anhttp2_conn_settings_frames_sent()` counts queued non-ACK SETTINGS frames
  (chunking included); `anhttp2_conn_settings_frames_acked()` counts received
  ACK frames. `anhttp2_conn_state_flags()` returns `ANHTTP2_CONN_*` bits:
  `STARTED`, `PREFACE_QUEUED`, `LOCAL_SETTINGS_SENT`,
  `LOCAL_SETTINGS_ACKED` (sent > 0 and acked >= sent), `PEER_SETTINGS_RECEIVED`,
  `GOAWAY_SENT`, `GOAWAY_RECEIVED`, `ERROR`.
- `anhttp2_conn_set_auto(conn, flags)` / `anhttp2_conn_get_auto(conn)` control
  `ANHTTP2_AUTO_SETTINGS_ACK` (1), `ANHTTP2_AUTO_PING_ACK` (2),
  `ANHTTP2_AUTO_WINDOW_UPDATE` (4), `ANHTTP2_AUTO_GOAWAY` (8). The default is
  all four (15); `0` makes all policy explicit. Automatic actions are evaluated
  after each feed and only enqueue outgoing bytes:
  - non-ACK SETTINGS queues an empty SETTINGS ACK when auto-settings is on and
    the feed did not end in a connection error; explicit API:
    `anhttp2_conn_submit_settings_ack()`;
  - non-ACK PING queues a PING ACK with the same 64-bit opaque value; explicit
    API: `anhttp2_conn_submit_ping(conn, opaque, ack=true)`;
  - receive DATA replenishment (below) queues WINDOW_UPDATE; explicit API:
    `anhttp2_conn_submit_window_update(conn, stream, increment)`;
  - a connection error queues GOAWAY with the last processed peer stream id,
    the error code and empty debug data via `anhttp2_conn_submit_goaway(conn,
    last_stream_id, error_code, debug, debug_len)`; explicit calls mark
    `GOAWAY_SENT` and refuse later new local streams. There is no automatic
    RST_STREAM on `STREAM_ERROR` events; the caller observes events and submits
    `anhttp2_conn_submit_rst_stream(conn, stream_id, error_code)`.
- `anhttp2_conn_error_code(conn)` returns the sticky connection error code
  (`0` none, `1..13`, `-1` invalid handle) and `anhttp2_conn_last_error(conn)`
  returns the last local driver error (negative return code, `0` none).

### Request/response/trailer headers and DATA

- Header input reuses `anhttp2_header` records (`const uint8_t *name`/`len`,
  `value`/`len`, `flags`, `sizeof == 40`). `count == 0` is allowed (an empty
  header block still emits any pending HPACK table-size update). `flags` bits
  0/1 are `ANHTTP2_HEADER_NEVER_INDEX` (sensitive, HPACK `0001`) and
  `ANHTTP2_HEADER_NO_INDEX` (`0000`); other bits are rejected.
- Send-side validation is deliberately basic syntax/ordering: non-empty
  lowercase field names with `tchar` characters (optional leading `:` for
  pseudo headers), pseudo headers before regular fields, field values without
  CR/LF/NUL or other C0/DEL controls (HTAB/SP/VCHAR/obs-text allowed), valid
  flags, and header-list size `name + value + 32` per field bounded by the
  peer's `MAX_HEADER_LIST_SIZE` (exceeding returns `-100 - ENHANCE_YOUR_CALM`
  = `-111`). Required pseudo headers, content-length consistency and other HTTP
  semantics are still validated by the receiver (and inherited gaps below).
- `anhttp2_conn_submit_request(conn, headers, count, end_stream,
  stream_id_out)` is client-only; it allocates the next odd local stream id,
  enforces peer `MAX_CONCURRENT_STREAMS`/GOAWAY/connection error (returning
  `-100 - REFUSED_STREAM` = `-107`), encodes one HPACK block in call order with
  the connection's shared encoder, splits it into HEADERS + CONTINUATION frames
  according to the peer's `MAX_FRAME_SIZE`, and returns the stream id through
  `stream_id_out` (optional).
- `anhttp2_conn_submit_response(conn, stream_id, headers, count, end_stream)` is
  server-only and requires an existing peer-initiated stream in `open` or
  `half-closed(remote)`. `anhttp2_conn_submit_headers(conn, stream_id, headers,
  count, end_stream)` works on any active stream whose local half is still open
  (for example trailers with `end_stream=true`, or a request on a stream opened
  by `anhttp2_conn_begin_stream`); `stream_id == 0` is rejected for the generic
  call. HEADERS carries `END_STREAM` when requested and `END_HEADERS` on the
  last frame; continuation frames are emitted atomically in order.
- `anhttp2_conn_submit_data(conn, stream_id, data, len, end_stream)` copies the
  input bytes immediately (caller buffer may be freed on return) and returns
  the accepted byte count (`>= 0`, `0` for a zero-length DATA frame) or a
  negative error. DATA is framed in chunks no larger than the peer's
  `MAX_FRAME_SIZE` and only as peer connection and stream send windows allow.
  Windows are deducted when a frame is serialized, not at submission; blocked
  bytes remain in the ordered pending queue and are resumed automatically after
  a received WINDOW_UPDATE or SETTINGS change and the next feed/flush. The final
  frame carries `END_STREAM`; local half-closed/closed transitions happen when
  that frame is queued to the output (zero-length DATA with `end_stream=true` is
  a valid empty final frame). A stream with queued/pending END_STREAM rejects
  further data/header submission with `-100 - STREAM_CLOSED` (`-105`).
- Trailer HEADERS wait behind earlier DATA on the same stream in the pending
  queue. Control frames (`SETTINGS`, `PING`, `GOAWAY`, `WINDOW_UPDATE`,
  `RST_STREAM`, `PRIORITY`, SETTINGS ACK) are not flow-controlled and may pass
  blocked DATA while preserving submission order among themselves.
- `anhttp2_conn_submit_rst_stream(conn, stream_id, error_code)` queues
  RST_STREAM, purges pending HEADERS/DATA for that stream, and removes the
  stream. `anhttp2_conn_submit_priority(conn, stream_id, exclusive, dependency,
  weight)` queues a PRIORITY frame (frame only; no scheduling). RST_STREAM is
  required on an existing active stream (unknown/closed streams return an
  error). `anhttp2_conn_submit_goaway()` encodes debug data into the frame
  (respecting peer `MAX_FRAME_SIZE`, oversized returns `-106`).
- Closed/reset streams are removed from the existing stream table as before;
  `anhttp2_conn_stream_state()`/reporting returns `-1` for them, while active
  states expose `open` (3), `half-closed(local)` (4), `half-closed(remote)`
  (5), etc. Remote END_STREAM and content-length validation keep the existing
  receive-side behaviour.

### HPACK table synchronization

The connection's lazy encoder is created from the current peer
`SETTINGS_HEADER_TABLE_SIZE` (default 4096); if that differs from 4096 the first
block emits the required dynamic table size update. Later peer
`HEADER_TABLE_SIZE` settings call the encoder's scheduled size update path, so
the update is emitted at the start of the next header block. Local
`HEADER_TABLE_SIZE` configures the connection decoder's accepted maximum
(`hpack_dec_set_max_table_size`), and local `MAX_HEADER_LIST_SIZE` configures
the decoder list limit. Encoded blocks are produced synchronously in submission
order, so decoder state stays sequential across CONTINUATION frames, queued
DATA and trailers. Received peer `HEADER_TABLE_SIZE` no longer shrinks the
decoder limit (it limits our encoder); existing decoder/list limit behavior for
local settings is unchanged.

### Flow control and WINDOW_UPDATE policy

- Receive windows: the connection receive window starts at 65535 and stream
  receive windows at the local `SETTINGS_INITIAL_WINDOW_SIZE`; send windows:
  connection 65535, stream at the peer's `SETTINGS_INITIAL_WINDOW_SIZE`.
  Received peer `SETTINGS_INITIAL_WINDOW_SIZE` adjusts existing stream send
  windows by the delta (including negative windows, matching the existing
  state machine). Local `SETTINGS_INITIAL_WINDOW_SIZE` submissions adjust
  existing stream receive windows by the delta and reject values that would
  underflow/overflow (`-103` FLOW_CONTROL_ERROR).
- `anhttp2_conn_local_window(conn, stream)` reads the local receive window
  (`stream 0` connection, `-1` unknown/invalid).
- With `AUTO_WINDOW_UPDATE` (default on), after a successful feed each DATA
  event whose stream window is at or below half of local
  `SETTINGS_INITIAL_WINDOW_SIZE` (and whose event lacks `END_STREAM`) queues a
  stream WINDOW_UPDATE restoring the stream window to the target; the
  connection window does the same against its 65535 initial target when at or
  below half. Each queued WINDOW_UPDATE is accounted locally through
  `conn_window_update_local`. With auto disabled, the caller must call
  `anhttp2_conn_submit_window_update()`, which validates increment/stream,
  envelopes the frame and performs the same local receive-window accounting.
- Flow-control charging follows the existing `conn.anl` semantics: the full
  DATA frame payload length parsed by the state machine (including padding and
  pad-length fields, per RFC 9113 §6.9.1) is charged to connection and stream
  receive windows; event `event_data` lengths still exclude padding. Outgoing
  DATA never adds padding. PRIORITY/SETTINGS/PING/GOAWAY and header frames are
  not flow-controlled.

### Outgoing queue and polling

- `anhttp2_conn_outgoing_len(conn)` and `anhttp2_conn_poll(conn, out, cap,
  out_len)` drain queued bytes in wire order. Both first run the pending
  serializer/flush so unblocked DATA is visible.
- `poll` follows the buffer rules with partial-drain semantics: `out_len` must
  be non-NULL; `out == NULL && cap > 0` returns `INVALID_ARGUMENT`;
  `out == NULL && cap == 0` is a size query (`*out_len = pending`, returning
  `BUFFER_TOO_SMALL` when pending > 0, `OK` with `0` when empty);
  `out != NULL && cap == 0` returns `OK` with `*out_len = 0` and consumes
  nothing; `out != NULL && cap > 0` copies `min(cap, pending)` bytes, advances
  the queue by that amount, sets `*out_len` to bytes copied and returns `OK`.
  Partial polls never lose data and no NUL terminator is appended. Spaces for
  blocked DATA are not included in `outgoing_len` until a window permits
  serialization.
- Every input span (headers, DATA, debug, settings) is copied before the call
  returns; output queue storage is owned by the connection and freed by
  `anhttp2_conn_free()`.

## Thread safety and integration notes (libuvcpp / HttpArena)

The C ABI now covers the send-side pieces needed by a sans-IO C++ HTTP/2
adapter: HPACK encode/decode with table size updates and sensitive/never-index
flags; parse/build for all standard and unknown frames; bidirectional
connection driver with request/response/trailer headers, HEADERS/CONTINUATION
splitting, flow-controlled DATA queueing, SETTINGS/PING/WINDOW_UPDATE/RST_STREAM/
GOAWAY/PRIORITY submission, automatic SETTINGS/PING ACKs and WINDOW_UPDATE
replenishment, partial-drain polling, shared encoder/decoder table negotiation,
event/error/state accessors, caller-buffer copy semantics and error names. This
repository does not modify libuvcpp/HttpArena.

Thread safety: each connection/HPACK/frame handle is single-threaded. The
AnLang runtime keeps process-global allocation state without a lock; callers
must serialize all calls on a handle and either serialize all handles in a
process or isolate runtimes per thread (for example `dlopen` separate copies or
`dlmopen(LM_ID_NEWLM, ...)`). Input/output buffers are never retained beyond
the call; event payloads remain resolvable until the next feed or free as
before.

Remaining gaps and unsupported items:

1. **No server push submission.** Receiving `PUSH_PROMISE` events is supported,
   but there is no `submit_push_promise`/reserved-local send path, and
   `SETTINGS_ENABLE_PUSH` is tracked/validated rather than enforcing push
   refusal beyond the existing receive-side rules.
2. **No priority scheduling / RFC 9218.** `submit_priority` emits a PRIORITY
   frame; queued DATA is drained FIFO per stream/control order without
   dependency weights or RFC 9218 PRIORITY headers.
3. **Send-side HTTP semantics are intentionally partial.** Syntax, flags,
   order and header-list size are checked; required pseudo headers,
   content-length matching, 1xx informational response sequencing, cookie
   splitting/coalescing and `:protocol` validation against SETTINGS remain
   inherited validation/receiver concerns (`COMPLIANCE.md`).
4. **No explicit `stream_close` event or user-data callbacks.** Stream closure
   is observed via stream state (`-1`/removed), RST_STREAM, GOAWAY and
   STREAM_ERROR events; there is no per-stream close callback. No automatic
   RST_STREAM is sent for received stream errors.
5. **No SETTINGS timeout or implicit RTT accounting.** SETTINGS ACKs are
   queued/observed but not timed; connection error GOAWAY debug data is empty
   unless submitted explicitly.
6. **Blocked queue visibility is coarse.** Callers see `outgoing_len`,
   per-stream `peer_window()` and normal WINDOW_UPDATE/SETTINGS events; there is
   no separate blocked-event callback.
7. **Copy and allocation overhead.** Feed, header encode and poll copy through
   caller buffers/private queues; the existing C ABI microbenchmark
   (`docs/BENCHMARKS.md`) quantifies parse/decode/encode overhead. A
   driver-specific microbenchmark was not added (optional); the driver smoke
   tests are functional/compliance tests, not HttpArena results.

## Microbenchmark

`make bench-capi` compiles `tests/bench/bench_capi.c` and runs
`tests/bench/bench_capi.py` on `tests/bench/messages.bin` (same message bundle
as the five-column benchmark). It measures C ABI ns/op and Callgrind Ir/op with
header/payload copies and result handles included; this is a C ABI
microbenchmark, **not** an HttpArena end-to-end result. Results and methodology
are recorded in [BENCHMARKS.md](BENCHMARKS.md) (`C ABI microbenchmark`).
