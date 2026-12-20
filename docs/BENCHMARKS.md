# Benchmarks

## Machine and build

- CPU: Intel(R) Core(TM) Ultra 5 125H
- OS: Linux 6.14.0-37-generic (Ubuntu), clang 18.1.3
- Pinned to core 0 with `taskset -c 0`
- Alternating rounds: `ROUNDS=15`, 1 repeat = 15 samples per tool/workload;
  median and min reported (JSON output of `tests/bench/run_bench.py`).
- Compilers:
  - `nghttp2_o3`: `clang -O3` linking nghttp2 1.72.0 `libnghttp2.a`
  - `nghttp2_native`: `clang -O3 -march=native`
  - `hidi`: `clang++ -std=c++20 -O3 -march=native -ffunction-sections -fdata-sections`
    with hpack 1.2.2 + hidi `h2protocol.cpp`
  - `anhttp2_native`: `anlangc build --cpu native`
  - `anhttp2_baseline`: `anlangc build --cpu baseline`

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
  `conn_new_ex` + `conn_feed` + event consumption.

## Baseline results (15 alternating rounds, median ns/op)

| workload | nghttp2 -O3 (ns) | nghttp2 native (ns) | hidi (ns) | anhttp2 native (ns) | anhttp2 baseline (ns) | nghttp2/anhttp2 | hidi/anhttp2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| hpack_decode_browser | 3871.6 | 3867.5 | 3341.1 | 5466.0 | 5202.2 | 0.71x | 0.61x |
| hpack_decode_100 | 23233.3 | 23210.8 | 25548.3 | 37364.1 | 36779.6 | 0.62x | 0.68x |
| hpack_encode_browser | 480.9 | 477.8 | 466.7 | 1939.4 | 1916.5 | 0.25x | 0.24x |
| hpack_encode_100 | 17382.2 | 17390.1 | 18292.6 | 60116.6 | 60677.0 | 0.29x | 0.30x |
| huffman_decode | 16783.5 | 16884.8 | 12789.7 | 22064.1 | 21463.2 | 0.76x | 0.58x |
| frame_parse_small | 10.5 | 10.0 | 22.0 | 18.0 | 17.2 | 0.58x | 1.22x |
| data_16k | 479.3 | 320.0 | 195.8 | 736.3 | 1008.3 | 0.65x | 0.27x |
| request_stream | 1395.1 | 1402.3 | 515.6 | 5452.9 | 5843.1 | 0.26x | 0.09x |
| headers_block | 30058.6 | 30142.6 | 27435.5 | 49970.3 | 51012.2 | 0.60x | 0.55x |

Peak RSS measured with `/usr/bin/time -f %M` on one bundle pass:

| tool | peak RSS (KB) |
| --- | ---: |
| nghttp2 -O3 | 1996 |
| nghttp2 native | 2060 |
| hidi | 3632 |
| anhttp2 native | 320276 |
| anhttp2 baseline | 320916 |

The anhttp2 RSS figure is dominated by the benchmark loop running tens of
thousands of decode/encode iterations in one process and the AnLang runtime
retaining allocations across iterations; it is not the live per-connection
footprint. The connection state header is 40 x u32 (160 bytes), each active
stream record is 12 x u32 (48 bytes), each event record is 16 x u32 (64 bytes),
and HPACK dynamic entries store pinned name/value strings plus 4 x u32 payload
bookkeeping per entry. A workspace/toolchain-level allocator improvement or
explicit per-iteration reset API is the next step for the memory target.

## Target status (first round)

First-stage target: strictly beat nghttp2 (target >= 1.2x) on every workload and
be within +-5% of hidi or faster. Second-stage target: >= 1.2x faster than hidi
and lower peak RSS/per-connection memory.

Current baseline: **neither stage is reached yet**. Ratios nghttp2/anhttp2 and
hidi/anhttp2 are above 1.0 only for `frame_parse_small` vs hidi (1.22x); all
other workloads are slower than both references. This is the honest first-round
baseline, not a final result. Identified gaps to address in follow-up rounds:

1. **HPACK encoder** (`hpack_encode_*`, 0.25-0.33x): anhttp2 re-slices strings
   (`str.slice`) and linearly scans the static and dynamic tables for every
   header (`static_lookup_exact`, `static_lookup_name`, `hp_enc_find_exact/name`)
   and allocates the encoded block through `bytes` + repeated pushes. The
   references use compact static tables and hash/search indexes; adding a
   first-byte/length index and a direct bytes fast path is the main fix.
2. **HPACK decoder** (`hpack_decode_*`, 0.61-0.70x): per-header `str.slice`
   allocation for static lookups, repeated pin of every name/value, and fresh
   decoder allocation per iteration. Reusing a decoder across blocks and
   avoiding copies for static table entries would cut most of the gap.
3. **Connection request_stream** (0.26x vs nghttp2, 0.09x vs hidi): event
   emission uses 16 individual `vec.push_u32` calls, header events pin every
   name/value separately, and header semantic validation is performed in lots
   of small `.anl` calls. Batch event pushes (`vec.append_u32_6`/`append5`),
   avoid per-header pins for validation-only paths, and keep the hidi harness in
   mind as an optimistic lower bound (it does not run full stream/HTTP
   validation).
4. **Huffman decode** (0.62x vs hidi): scalar byte-at-a-time nibble loop in
   `.anl`; adding a 256-entry byte lookup or `simd.load_str16` table path would
   help.
5. **data_16k** (0.29x vs hidi): anhttp2 `frame_parse` validates all rules and
   the checksum loop uses `.anl` per-8-byte loads; a fast path for complete
   DATA frames and wider vector loads would close the gap.

No workloads were removed or re-scoped; the above numbers are the measured
baseline used for subsequent optimization rounds.
