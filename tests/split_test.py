#!/usr/bin/env python3
"""Split invariance: every connection corpus is fed whole and split at every
single byte boundary (and byte-by-byte); the emitted event/verdict stream must
be identical."""
import os
import struct
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANHTP2 = os.path.join(ROOT, "build", "anhttp2")

PREF = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"


def frame(ft, flags, stream, payload=b""):
    return struct.pack(">I", len(payload))[1:] + bytes([ft, flags]) + struct.pack(">I", stream) + payload


def hx_header_block():
    return bytes.fromhex("828684410f7777772e6578616d706c652e636f6d")


def unittest_block():
    return bytes.fromhex("828684418cf1e3c2e5f23a6ba0ab90f4ff")


def corpus():
    block = unittest_block()
    settings = frame(4, 0, 0, b"")
    req = frame(1, 0x5, 1, block)  # END_HEADERS|END_STREAM
    req_cont = frame(1, 0x1, 1, block[:5]) + frame(9, 0x4, 1, block[5:])
    data = frame(0, 0x1, 1, b"hello")
    ping = frame(6, 0, 0, b"12345678")
    wu = frame(8, 0, 0, struct.pack(">I", 100))
    rst = frame(3, 0, 3, struct.pack(">I", 8))
    prio = frame(2, 0, 5, struct.pack(">IB", 1, 10))
    bad_wu = frame(8, 0, 0, b"\0\0\0\0")
    bad_cont = frame(1, 0x1, 1, block[:5]) + ping + frame(9, 0x4, 1, block[5:])
    flow = frame(0, 0, 1, b"x" * 100) + frame(8, 0, 1, struct.pack(">I", 10)) + frame(0, 0, 1, b"y" * 70)
    cases = [
        ("preface+settings+request", 1, 65536, 100, PREF + settings + req),
        ("data+ping+wu", 1, 65536, 100, PREF + settings + frame(1, 4, 1, block) + data + ping + wu),
        ("continuation", 1, 65536, 100, PREF + settings + req_cont),
        ("priority+rst", 1, 65536, 100, PREF + settings + prio + rst),
        ("bad window update", 1, 65536, 100, PREF + settings + bad_wu),
        ("bad continuation", 1, 65536, 100, PREF + settings + bad_cont),
        ("flow control", 1, 65536, 100, PREF + settings + frame(1, 4, 1, block) + flow),
        ("unknown frame", 1, 65536, 100,
         frame(0xfa, 0x33, 0, b"extpayload") + frame(0, 0x1, 1, b"")),
        ("client response", 0, 65536, 100,
         frame(4, 0, 0, b"") + frame(1, 0x5, 1, block)),
    ]
    return cases


def run(lines):
    p = subprocess.run([ANHTP2, "conn"], input="\n".join(lines) + "\n",
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("anhttp2 conn failed rc=%d: %s" % (p.returncode, p.stderr[:300]))
    out = []
    cur = None
    for l in p.stdout.splitlines():
        if l == "BEGIN":
            if cur is not None:
                out.append(cur)
            cur = []
        else:
            if cur is not None:
                cur.append(l)
    if cur is not None:
        out.append(cur)
    return out


def line_for(name, role, maxhl, maxc, chunks, nopen=0):
    return "%d 16384 %d %d %d %d %s" % (
        role, maxhl, maxc, nopen, len(chunks),
        " ".join(c.hex() if c else "-" for c in chunks))


def main():
    cases = corpus()
    total = 0
    for name, role, maxhl, maxc, data in cases:
        whole = [data]
        whole_out = run([line_for(name, role, maxhl, maxc, whole)])[0]
        # every single split point
        lines = []
        for i in range(1, len(data)):
            lines.append(line_for(name, role, maxhl, maxc, [data[:i], data[i:]]))
        outs = run(lines) if lines else []
        for i, rec in enumerate(outs):
            total += 1
            if rec != whole_out:
                print("split mismatch in", name, "at split", i + 1)
                print(" whole:", whole_out)
                print(" split:", rec)
                sys.exit(1)
        # byte-by-byte feed
        byte_chunks = [data[i:i + 1] for i in range(len(data))]
        rec = run([line_for(name, role, maxhl, maxc, byte_chunks)])[0]
        total += 1
        if rec != whole_out:
            print("byte-by-byte mismatch in", name)
            print(" whole:", whole_out)
            print(" split:", rec)
            sys.exit(1)
    print(f"split_test: {len(cases)} corpus cases, {total} split feeds identical")
    return 0


if __name__ == "__main__":
    sys.exit(main())
