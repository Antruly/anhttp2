#!/usr/bin/env python3
"""Benchmark workload definitions and bundle writer for all bench binaries.

Bundle format (little endian):
  u32 count
  for each entry:
    u8 kind
    u32 payload_len
    payload bytes

Kind 0: HPACK decode - payload is one compressed HPACK block.
Kind 1: HPACK encode - payload: u32 max_table, u32 nheaders,
        then nheaders * (u32 nlen, name, u32 vlen, value).
Kind 2: Huffman decode - payload is Huffman-coded bytes.
Kind 3: frame parse small - payload: u32 nframes, then
        nframes * (u32 flen, frame bytes).
Kind 4: data 16k - payload is one complete 16KB DATA frame.
Kind 5: request stream - payload is a server-role connection byte stream
        containing preface + SETTINGS + 1000 x (HEADERS + DATA).
Kind 6: headers block - payload is a server-role connection byte stream
        containing preface + SETTINGS + 20 x (HEADERS + 3 CONTINUATION).
All multi-byte integers in payloads are little endian.
"""
import os
import struct
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GEN = os.path.join(ROOT, "build", "nghttp2_gen")
ANHTTP2 = os.path.join(ROOT, "build", "anhttp2")

BENCH_NAMES = [
    "hpack_decode_browser",
    "hpack_decode_100",
    "hpack_encode_browser",
    "hpack_encode_100",
    "huffman_decode",
    "frame_parse_small",
    "data_16k",
    "request_stream",
    "headers_block",
]

BROWSER_HEADERS = [
    (":method", "GET"),
    (":scheme", "https"),
    (":path", "/search?q=formal+verification+http+parser&source=hp"),
    (":authority", "www.example.com"),
    ("user-agent", "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"),
    ("accept", "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"),
    ("accept-encoding", "gzip, deflate, br, zstd"),
    ("accept-language", "en-US,en;q=0.9,fr;q=0.8"),
    ("sec-ch-ua", "\"Chromium\";v=\"130\", \"Google Chrome\";v=\"130\", \"Not?A_Brand\";v=\"99\""),
    ("sec-ch-ua-mobile", "?0"),
    ("sec-ch-ua-platform", "\"macOS\""),
    ("sec-fetch-site", "same-origin"),
    ("sec-fetch-mode", "navigate"),
    ("sec-fetch-dest", "document"),
    ("cookie", "AEC=AVYB7cqVxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx; NID=518=Zxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"),
]

HUNDRED_HEADERS = [
    (":method", "POST"),
    (":scheme", "https"),
    (":path", "/api/v1/resource?page=1&limit=100"),
    (":authority", "api.example.com"),
    ("content-type", "application/json"),
    ("accept", "application/json"),
    ("user-agent", "anhttp2-bench/1.0"),
] + [(f"x-header-{i:03d}", f"value-{i:03d}-{'abcdefghij' * 3}") for i in range(93)]


def hx(s):
    return s.encode().hex() or "-"


def encode_lines(lines, seq=False):
    if not os.path.exists(GEN):
        raise SystemExit(f"missing {GEN}; run make build-bench")
    inp = "\n".join(lines) + "\n"
    args = [GEN] + (["seq"] if seq else [])
    p = subprocess.run(args, input=inp, capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit(f"nghttp2_gen failed: {p.stderr}")
    out = []
    for l in p.stdout.splitlines():
        if not l.startswith("OK "):
            raise SystemExit(f"nghttp2_gen failed line: {l}")
        out.append(bytes.fromhex(l.split()[1]) if len(l.split()) > 1 else b"")
    return out


def header_list_line(mt, headers):
    return f"{mt} {len(headers)} " + " ".join(hx(k) + " " + hx(v) for k, v in headers)


def frame(ftype, flags, stream, payload=b""):
    return struct.pack(">I", len(payload))[1:] + bytes([ftype, flags]) + struct.pack(">I", stream) + payload


def serialize_header_list(headers):
    out = bytearray()
    out += struct.pack("<I", len(headers))
    for k, v in headers:
        kb, vb = k.encode(), v.encode()
        out += struct.pack("<I", len(kb)) + kb
        out += struct.pack("<I", len(vb)) + vb
    return bytes(out)


def make_bundle():
    entries = []
    # 0: hpack_decode_browser (nghttp2 deflater, Huffman selected)
    blk_browser = encode_lines([header_list_line(4096, BROWSER_HEADERS)])[0]
    entries.append((0, blk_browser))
    # 1: hpack_decode_100
    blk_100 = encode_lines([header_list_line(4096, HUNDRED_HEADERS)])[0]
    entries.append((0, blk_100))
    # 2,3: encode workloads (raw header lists)
    for headers in (BROWSER_HEADERS, HUNDRED_HEADERS):
        entries.append((1, struct.pack("<I", 4096) + serialize_header_list(headers)))
    # 4: huffman_decode: 4KB UA value encoded with our Huffman encoder
    ua = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/130.0.0.0 Safari/537.36 anhttp2-benchmark-payload ")
    raw = (ua * ((4096 // len(ua)) + 1))[:4096].encode()
    p = subprocess.run([ANHTTP2, "huff-encode"], input=raw.hex() + "\n",
                       capture_output=True, text=True)
    if p.returncode != 0 or not p.stdout.startswith("OK "):
        raise SystemExit("huffman encode helper failed: " + p.stdout + p.stderr)
    entries.append((2, bytes.fromhex(p.stdout.split()[1])))
    # 5: frame_parse_small: mixed small frames
    small = []
    settings_payload = b"".join(struct.pack(">HI", i, v) for i, v in
                                [(3, 100), (4, 65535), (5, 16384), (1, 4096)])
    for _ in range(4):
        small.append(frame(4, 0, 0, settings_payload))
        small.append(frame(8, 0, 0, struct.pack(">I", 1024)))
        small.append(frame(6, 0, 0, b"12345678"))
        small.append(frame(3, 0, 1, struct.pack(">I", 8)))
        small.append(frame(0, 1, 1, b""))
    small_payload = struct.pack("<I", len(small))
    for f in small:
        small_payload += struct.pack("<I", len(f)) + f
    entries.append((3, small_payload))
    # 6: data_16k: one 16KB DATA frame
    data_payload = bytes((i * 7 + 3) & 0xFF for i in range(16384))
    entries.append((4, frame(0, 0, 1, data_payload)))
    # 7: request_stream: 1000 requests (persistent nghttp2 deflater)
    blocks = encode_lines([header_list_line(4096, BROWSER_HEADERS)] * 1000, seq=True)
    stream = bytearray(b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n")
    stream += frame(4, 0, 0, b"")
    for i, blk in enumerate(blocks):
        sid = 2 * i + 1
        stream += frame(1, 0x4, sid, blk)  # END_HEADERS
        stream += frame(0, 0x1, sid, b"payload!")  # END_STREAM
    entries.append((5, bytes(stream)))
    # 8: headers_block: 20 HEADERS+3 CONTINUATION groups of 100 headers
    large_blocks = encode_lines([header_list_line(4096, HUNDRED_HEADERS)] * 20)
    stream2 = bytearray(b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n")
    stream2 += frame(4, 0, 0, b"")
    for i, blk in enumerate(large_blocks):
        sid = 2 * i + 1
        q = max(1, len(blk) // 4)
        parts = [blk[0:q], blk[q:2*q], blk[2*q:3*q], blk[3*q:]]
        stream2 += frame(1, 0x1, sid, parts[0])  # END_STREAM, not END_HEADERS
        stream2 += frame(9, 0, sid, parts[1])
        stream2 += frame(9, 0, sid, parts[2])
        stream2 += frame(9, 0x4, sid, parts[3])  # END_HEADERS
    entries.append((6, bytes(stream2)))
    return entries


def write_bundle(path):
    entries = make_bundle()
    assert len(entries) == len(BENCH_NAMES), (len(entries), len(BENCH_NAMES))
    data = bytearray(struct.pack("<I", len(entries)))
    for kind, payload in entries:
        data += struct.pack("<BI", kind, len(payload))
        data += payload
    with open(path, "wb") as f:
        f.write(data)
    return entries


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "tests", "bench", "messages.bin")
    entries = write_bundle(path)
    print(f"wrote {path}: " + ", ".join(f"{n}={len(e[1])}B" for n, e in zip(BENCH_NAMES, entries)))
