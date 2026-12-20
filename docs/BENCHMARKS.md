# Benchmarks

## Machine and build

- CPU: Intel(R) Core(TM) Ultra 5 125H
- OS: Linux 6.14.0-37-generic (Ubuntu), clang 18.1.3
- Pinned to core 0 with `taskset -c 0`
- Alternating rounds: `ROUNDS=15`, `REPEATS=3` = 45 samples per tool/workload;
  cells show median / min ns per operation. JSON output of
  `tests/bench/run_bench.py` contains the full sample statistics.
- Compilers:
  - `nghttp2_o3`: `clang -O3` linking nghttp2 1.72.0 `libnghttp2.a`
  - `nghttp2_native`: `clang -O3 -march=native`
  - `hidi`: `clang++ -std=c++20 -O3 -march=native -ffunction-sections -fdata-sections`
    with hpack 1.2.2 + hidi `h2protocol.cpp`
  - `anhttp2_native`: `anlangc build --cpu native`
  - `anhttp2_baseline`: `anlangc build --cpu baseline`
- Toolchain: this round uses the local AnLangCode checkout
  (`ANLANGC=/home/zwy/projects/AnLangCode/build/anlangc`,
  `ANLANG_STD=/home/zwy/projects/AnLangCode/anlang/lib/std`, now the Makefile
  defaults), which provides the byte-buffer and unchecked-SIMD primitives used
  by the optimized paths. Override `ANLANGC` / `ANLANG_STD` to use another
  checkout or snapshot.

## Workloads (`tests/bench/messages.py`)

| Workload | Operation | Notes |
| --- | --- | --- |
| `hpack_decode_browser` | decode one block | 15-header browser request, Huffman block from nghttp2 deflater |
| `hpack_decode_100` | decode one block | 100-header request, Huffman block from nghttp2 deflater |
| `hpack_encode_browser` | encode one block | same 15 headers, one persistent encoder across iterations |
| `hpack_encode_100` | encode one block | same 100 headers, one persistent encoder |
| `huffman_decode` | decode one string | 4 KB user-agent value Huffman-coded |
| `frame_parse_small` | parse one frame | mixed SETTINGS/WINDOW_UPDATE/PING/RST/empty DATA stream |
| `data_16k` | parse + touch payload | 16 KB DATA frame, header parse and 8-byte XOR checksum |
| `request_stream` | process one request | server connection: preface + SETTINGS + 1000 x (HEADERS + DATA), full state machine/events (anhttp2, nghttp2 session) |
| `headers_block` | decode one header block | 20 HEADERS + 3 CONTINUATION groups of a 100-header Huffman block |

Notes on口径 (methodology):

- nghttp2 frame workloads use internal `nghttp2_frame_unpack_frame_hd` and
  `nghttp2_frame_unpack_*_payload` helpers (the same frame path used by the
  differential oracle) plus nghttp2's public HPACK APIs (`nghttp2_hd_inflate_hd3`,
  `nghttp2_hd_deflate_hd2`, `nghttp2_hd_huff_decode`). `request_stream` and
  `headers_block` additionally run nghttp2's server session through
  `nghttp2_session_mem_recv`.
- hidi uses `hpack::decoder`, `hpack::encoder` (`encode_headers_block<true,true>`),
  `hpack::huffman_decode`, and hidi `h2protocol` frame parsers
  (`frame_header::parse`, `settings_frame::parse`, `rst_stream::parse`,
  `ping_frame::parse`, `goaway_frame::parse`, `window_update_frame::parse`).
  For `request_stream` and `headers_block` the hidi harness iterates frames with
  `frame_header::parse` and decodes header blocks with hpacklib; it does not
  include hidi's full connection/HTTP validation layer. This makes the hidi
  column a lower bound for a complete engine.
- anhttp2 measures its public library APIs: `hpack_dec_decode` (fresh decoder per
  iteration), `hpack_enc_encode`, `huffman_decode`, `frame_parse`,
  `conn_new_ex` + `conn_feed` + event consumption. The benchmark harness uses
  the runtime `args`/`file`/`time` builtins directly and a 32-byte SIMD XOR
  checksum; workloads, iteration counts and measured work are unchanged.

## Results (round 2, 3 x 15 alternating rounds, median / min ns/op)

| workload | nghttp2 -O3 (ns) | nghttp2 native (ns) | hidi (ns) | anhttp2 native (ns) | anhttp2 baseline (ns) | nghttp2/anhttp2 | hidi/anhttp2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| hpack_decode_browser | 5082.4 / 4936.6 | 5063.3 / 4721.2 | 4498.7 / 3955.0 | 3309.0 / 3027.3 | 3282.1 / 3016.7 | 1.54x | 1.36x |
| hpack_decode_100 | 30270.6 / 29789.1 | 30484.1 / 27895.9 | 34583.4 / 29723.4 | 16520.7 / 15078.6 | 16922.5 / 15294.0 | 1.83x | 2.09x |
| hpack_encode_browser | 629.3 / 577.2 | 633.7 / 554.6 | 618.1 / 515.4 | 464.9 / 423.7 | 463.4 / 422.0 | 1.35x | 1.33x |
| hpack_encode_100 | 22707.9 / 22106.0 | 23299.2 / 20724.5 | 24714.8 / 21774.7 | 18362.4 / 16203.2 | 18958.2 / 17079.6 | 1.24x | 1.35x |
| huffman_decode | 21823.1 / 20737.6 | 22512.0 / 19886.7 | 17254.9 / 15851.1 | 12992.8 / 11682.2 | 13446.9 / 12416.9 | 1.68x | 1.33x |
| frame_parse_small | 13.1 / 11.0 | 12.9 / 11.1 | 28.5 / 26.2 | 7.7 / 7.1 | 7.6 / 6.7 | 1.69x | 3.70x |
| data_16k | 605.8 / 515.2 | 422.4 / 368.9 | 258.8 / 231.9 | 247.9 / 237.0 | 236.1 / 216.5 | 2.44x | 1.04x |
| request_stream | 1842.1 / 1700.0 | 1846.8 / 1643.6 | 718.2 / 623.4 | 1461.3 / 1323.4 | 1511.7 / 1369.3 | 1.26x | 0.49x |
| headers_block | 40072.6 / 37005.1 | 40542.8 / 35786.7 | 37246.1 / 33908.3 | 22596.6 / 20023.6 | 23058.7 / 21684.2 | 1.77x | 1.65x |

All anhttp2 input paths now reuse `bytes` buffers, hash-index the static table,
use compact dynamic-table order/hash indexes, batch event writes, validate HTTP
fields from spans, and encode/decode Huffman with packed pair/12-bit tables.

## Peak RSS

Measured with `/usr/bin/time -f %M` on one bundle pass by
`tests/bench/run_bench.py`:

| tool | round 1 peak RSS (KB) | round 2 peak RSS (KB) |
| --- | ---: | ---: |
| nghttp2 -O3 | 1872 | 1872 |
| nghttp2 native | 1872 | 1808 |
| hidi | 3440 | 3660 |
| anhttp2 native | 320004 | 12788 |
| anhttp2 baseline | 320920 | 12688 |

Round-1 RSS was dominated by per-header `str.slice`/`str.pin` allocations that
the runtime retained across the tens of thousands of benchmark iterations. The
decoder and encoder now write into reusable connection/decoder `bytes` buffers,
expose header bytes as zero-copy string views, and drop transient lookup
strings. `huffman_decode` also allocates an exact-sized output string instead of
retaining a 2x-capacity buffer.

The remaining ~12.5 MB is mostly the immutable `huffman_decode` workload output:
2,020 calls x 4,096-byte decoded strings (~8.3 MB) are retained because AnLang
strings have no explicit free/reset operation; the rest is runtime/allocator
overhead and the benchmark bundle. Per-connection live state stays in the KB
range (header/event/stream records are small `u32` vectors, dynamic tables are
bounded by the configured table size).

## Target status (round 2)

First-stage target: beat nghttp2 by >= 1.2x on every workload and be within
+-5% of hidi (or faster). Second-stage target: >= 1.2x faster than hidi
everywhere and lower peak RSS than both references.

- **vs nghttp2**: all nine workloads beat nghttp2 by 1.24x-2.44x, so the
  >= 1.2x requirement against nghttp2 is met across the board.
- **vs hidi**: eight of nine workloads are faster than hidi or within 5%
  (`data_16k` 1.04x; the rest 1.33x-3.70x). `request_stream` is 0.49x of hidi.
  The hidi harness for that workload only parses frames and decodes HPACK; it
  skips stream state, flow control, event emission and HTTP semantic validation,
  so its number is a lower bound rather than an equivalent engine (documented
  above). With the full workload scope included, first-stage is therefore
  **met for every nghttp2 comparison and 8/9 hidi comparisons, not fully met on
  `request_stream` vs the reduced-scope hidi harness**.
- **Stage 2**: **not reached**. `request_stream` (0.49x hidi) and `data_16k`
  (1.04x hidi) are below 1.2x, and peak RSS (12.5 MB) is still above hidi
  (3.6 MB) and nghttp2 (1.8 MB). All other workloads exceed 1.2x hidi.

## Remaining gaps and needed primitives

1. **`request_stream` vs hidi lower bound**: callgrind attributes ~53M
   instructions per 6,000 requests to (in order) `hpack_dec_decode_into` (~17.3M:
   indexed dynamic-entry copy into the contiguous header body and span
   bookkeeping), HTTP validation (~13M: whole-block control-byte scan plus
   per-header name/value and pseudo-header checks), Huffman decoding of the
   repeated `:path` literal (~6.9M), and the connection/frame/event loop
   (~6M). The next step would be caching per-dynamic-entry validation results
   (as nghttp2 does with its rcbuf VALIDATED flags) and avoiding materialising
   indexed dynamic values into the contiguous body for callers that never read
   them; both require API/internal layout work.
2. **`hpack_encode_100`**: ~55% of time is Huffman-encoding strings that are
   evicted from the 4096-byte dynamic table each iteration, and ~20% is dynamic
   table eviction/append churn. The packed ASCII-pair encoder still performs one
   inlined `bytes.append_u8`/`append2_u8` check per output byte.
3. **`huffman_decode`**: the 12-bit table loop writes one/two bytes per symbol
   through `bytes.append*` bounds/capacity checks; a raw-pointer or
   `bytes.set_len`/unchecked-store primitive (plus `vec.get_u32_unchecked` /
   `str` pointer access for hot loops) would remove the remaining wrapper cost.
4. **RSS**: an explicit `str.free`/refcount or arena reset primitive is needed
   to release immutable result strings such as the `huffman_decode` outputs
   (or a benchmark-facing decode-into-buffer API, without changing the measured
   workload).
