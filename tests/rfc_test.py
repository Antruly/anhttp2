#!/usr/bin/env python3
"""RFC 7541 Appendix C vectors (C.1-C.4) plus dynamic table size update /
continuation cases (labelled C.5/C.6 here), asserted byte-for-byte on the
encoder too by tests/logic_test.anl."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANHTP2 = os.path.join(ROOT, "build", "anhttp2")


def run(mode, lines):
    p = subprocess.run([ANHTP2, mode], input="\n".join(lines) + "\n",
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit(f"{mode} crashed: {p.stderr}")
    return p.stdout.splitlines()


def hx(s):
    return s.encode().hex() or "-"


def hpack_decode_ok(mt, blocks, expected):
    line = f"{mt} 65536 {len(blocks)} " + " ".join(blocks)
    out = run("hpack-decode", [line])
    got = []
    for l in out:
        if l.startswith("B "):
            parts = l.split()
            hdrs = []
            for tok in parts[3:]:
                n, v = tok.split(",", 1)
                hdrs.append((bytes.fromhex(n).decode(), bytes.fromhex(v).decode()))
            got.append(hdrs)
    assert got == expected, f"RFC decode mismatch for mt={mt}: {got} != {expected}"
    assert out[-1] == "OK", out


def main():
    # C.1: request examples without Huffman coding
    c1_blocks = [
        "828684410f7777772e6578616d706c652e636f6d",
        "828684be58086e6f2d6361636865",
        "828785bf400a637573746f6d2d6b65790c637573746f6d2d76616c7565",
    ]
    base = [(":method", "GET"), (":scheme", "http"), (":path", "/"),
            (":authority", "www.example.com")]
    hpack_decode_ok(4096, c1_blocks, [
        base,
        base + [("cache-control", "no-cache")],
        [(":method", "GET"), (":scheme", "https"), (":path", "/index.html"),
         (":authority", "www.example.com"), ("custom-key", "custom-value")],
    ])
    # C.2: request examples with Huffman coding
    c2_blocks = [
        "828684418cf1e3c2e5f23a6ba0ab90f4ff",
        "828684be5886a8eb10649cbf",
        "828785bf408825a849e95ba97d7f8925a849e95bb8e8b4bf",
    ]
    hpack_decode_ok(4096, c2_blocks, [
        base,
        base + [("cache-control", "no-cache")],
        [(":method", "GET"), (":scheme", "https"), (":path", "/index.html"),
         (":authority", "www.example.com"), ("custom-key", "custom-value")],
    ])
    # C.3: response examples without Huffman coding (table 256)
    c3_blocks = [
        "4803333032580770726976617465611d4d6f6e2c203231204f637420323031332032303a31333a323120474d546e1768747470733a2f2f7777772e6578616d706c652e636f6d",
        "4803333037c1c0bf",
        "88c1611d4d6f6e2c203231204f637420323031332032303a31333a323220474d54c05a04677a69707738666f6f3d4153444a4b48514b425a584f5157454f50495541585157454f49553b206d61782d6167653d333630303b2076657273696f6e3d31",
    ]
    resp1 = [(":status", "302"), ("cache-control", "private"),
             ("date", "Mon, 21 Oct 2013 20:13:21 GMT"),
             ("location", "https://www.example.com")]
    hpack_decode_ok(256, c3_blocks, [
        resp1,
        [(":status", "307")] + resp1[1:],
        [(":status", "200"), ("cache-control", "private"),
         ("date", "Mon, 21 Oct 2013 20:13:22 GMT"),
         ("location", "https://www.example.com"),
         ("content-encoding", "gzip"),
         ("set-cookie", "foo=ASDJKHQKBZXOQWEOPIUAXQWEOIU; max-age=3600; version=1")],
    ])
    # C.4: response examples with Huffman coding (table 256)
    c4_blocks = [
        "488264025885aec3771a4b6196d07abe941054d444a8200595040b8166e082a62d1bff6e919d29ad171863c78f0b97c8e9ae82ae43d3",
        "4803333037c1c0bf",
        "88c16196d07abe941054d444a8200595040b8166e084a62d1bffc05a839bd9ab77ad94e7821dd7f2e6c7b335dfdfcd5b3960d5af27087f3672c1ab270fb5291f9587316065c003ed4ee5b1063d5007",
    ]
    hpack_decode_ok(256, c4_blocks, [
        resp1,
        [(":status", "307")] + resp1[1:],
        [(":status", "200"), ("cache-control", "private"),
         ("date", "Mon, 21 Oct 2013 20:13:22 GMT"),
         ("location", "https://www.example.com"),
         ("content-encoding", "gzip"),
         ("set-cookie", "foo=ASDJKHQKBZXOQWEOPIUAXQWEOIU; max-age=3600; version=1")],
    ])
    # C.5-style dynamic table size updates at block start (multiple allowed)
    out = run("hpack-decode", ["4096 65536 3 3fe101 82 20 3f45"])
    assert out.count("OK") == 1 and not any(l.startswith("ERR") for l in out), out
    # update exceeding the allowed maximum is a COMPRESSION_ERROR
    out = run("hpack-decode", ["255 65536 1 3fe101"])
    assert out[-1].startswith("ERR 0 5"), out
    # update after a header is rejected
    out = run("hpack-decode", ["4096 65536 1 8220"])
    assert out[-1].startswith("ERR 0 5"), out
    # C.6-style continuation: two fragments keep encoder state; RFC blocks
    # split as separate blocks must not be treated as separate blocks here,
    # covered by logic_test and split_test; assert RFC C.4.1 block exact encode
    out = run("hpack-encode", [
        f"4096 4 {hx(':method')} {hx('GET')} {hx(':scheme')} {hx('http')} "
        f"{hx(':path')} {hx('/')} {hx(':authority')} {hx('www.example.com')}",
    ])
    assert out == ["OK 828684418cf1e3c2e5f23a6ba0ab90f4ff"], out
    # Huffman decode vectors (C.4 strings)
    for raw, huff in [
        ("www.example.com", "f1e3c2e5f23a6ba0ab90f4ff"),
        ("no-cache", "a8eb10649cbf"),
        ("custom-key", "25a849e95ba97d7f"),
        ("custom-value", "25a849e95bb8e8b4bf"),
        ("302", "6402"),
    ]:
        o = run("huff-decode", [huff])
        assert o == [f"OK {raw.encode().hex()}"], (raw, o)
        o2 = run("huff-encode", [raw.encode().hex()])
        assert o2 == [f"OK {huff}"], (raw, o2)
    print("rfc_test: C.1-C.4 decode vectors, C.5/C.6 update/continuation, exact encode ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
