# Changelog

All notable changes to anhttp2 are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project follows
semantic versioning; while pre-1.0, releases increment the minor version.
Entries are generated from conventional commit subjects.

## [Unreleased]

### Added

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
- Repository rules and documentation aligned with the AnLang repositories.
