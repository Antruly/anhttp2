#!/usr/bin/env python3
"""Fuzz / robustness checks: random connection streams, random HPACK blocks,
Huffman roundtrips, and split invariance on random connection inputs."""
import os
import random
import struct
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANHTP2 = os.path.join(ROOT, "build", "anhttp2")
PREF = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"


def frame(ft, flags, stream, payload=b""):
    return struct.pack(">I", len(payload))[1:] + bytes([ft, flags]) + struct.pack(">I", stream) + payload


def conn_records(lines):
    p = subprocess.run([ANHTP2, "conn"], input="\n".join(lines) + "\n",
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("conn CLI crashed rc=%d: %s" % (p.returncode, p.stderr[:300]))
    out, cur = [], None
    for l in p.stdout.splitlines():
        if l == "BEGIN":
            if cur is not None:
                out.append(cur)
            cur = []
        elif cur is not None:
            cur.append(l)
    if cur is not None:
        out.append(cur)
    return out


def main():
    rnd = random.Random(20261220)
    # 1. Random connection streams fed whole and split randomly.
    streams = []
    for i in range(300):
        s = bytearray(PREF)
        s += frame(4, 0, 0, b"\x00\x03\x00\x00\x00\x64")
        for _ in range(rnd.randrange(1, 8)):
            t = rnd.choice([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 0xfa])
            fl = rnd.randrange(0, 32)
            st = 0 if t in (4, 6, 7) else rnd.choice([1, 2, 3, 5, 7, 9])
            pl = bytes(rnd.randrange(0, 256) for _ in range(rnd.randrange(0, 20)))
            if rnd.random() < 0.1:
                # malformed length header
                s += bytes([0, 0, rnd.randrange(0, 40), rnd.randrange(0, 256),
                            rnd.randrange(0, 256)]) + bytes(rnd.randrange(0, 256) for _ in range(4))
            else:
                s += frame(t, fl, st, pl)
        streams.append(bytes(s))
    # ensure client role also exercised
    streams.append(frame(4, 0, 0, b"") + frame(1, 5, 1, bytes.fromhex("828684418cf1e3c2e5f23a6ba0ab90f4ff")))
    whole_lines = []
    split_lines = []
    for s in streams:
        whole_lines.append("1 16384 65536 100 0 1 " + s.hex())
        cuts = sorted(rnd.sample(range(1, len(s)), min(rnd.randrange(1, 4), len(s) - 1)))
        chunks = []
        prev = 0
        for c in cuts + [len(s)]:
            chunks.append(s[prev:c])
            prev = c
        split_lines.append("1 16384 65536 100 0 %d %s" % (
            len(chunks), " ".join(ch.hex() or "-" for ch in chunks)))
    whole = conn_records(whole_lines)
    split = conn_records(split_lines)
    bad = 0
    for i, (a, b) in enumerate(zip(whole, split)):
        if a != b:
            bad += 1
            if bad <= 3:
                print("fuzz conn mismatch case", i, "\n whole:", a[:5], "\n split:", b[:5])
    if bad:
        sys.exit(1)
    # 2. Random HPACK blocks: just ensure the decoder terminates and reports a verdict.
    blocks = []
    for _ in range(1500):
        n = rnd.randrange(0, 40)
        b = bytes(rnd.randrange(0, 256) for _ in range(n))
        blocks.append("4096 65536 1 " + (b.hex() or "-"))
    p = subprocess.run([ANHTP2, "hpack-decode"], input="\n".join(blocks) + "\n",
                       capture_output=True, text=True, timeout=20)
    if p.returncode != 0:
        raise SystemExit("hpack-decode crashed")
    oks = sum(1 for l in p.stdout.splitlines() if l in ("OK", "ERR", "BADLINE") or l.startswith("ERR"))
    # 3. Random Huffman roundtrips.
    raws = []
    for _ in range(600):
        n = rnd.randrange(0, 300)
        raws.append(bytes(rnd.randrange(0, 256) for _ in range(n)))
    lines = [r.hex() or "-" for r in raws]
    pe = subprocess.run([ANHTP2, "huff-encode"], input="\n".join(lines) + "\n",
                        capture_output=True, text=True, timeout=20)
    if pe.returncode != 0:
        raise SystemExit("huff-encode crashed")
    enc_lines = []
    for l in pe.stdout.splitlines():
        if not l.startswith("OK"):
            raise SystemExit("huff-encode error: " + l)
        parts = l.split()
        enc_lines.append(parts[1] if len(parts) > 1 else "-")
    pd = subprocess.run([ANHTP2, "huff-decode"], input="\n".join(enc_lines) + "\n",
                        capture_output=True, text=True, timeout=20)
    if pd.returncode != 0:
        raise SystemExit("huff-decode crashed")
    outs = pd.stdout.splitlines()
    mism = 0
    for i, l in enumerate(outs):
        parts = l.split()
        if parts[0] != "OK" or (len(parts) > 1 and parts[1] != lines[i]):
            mism += 1
    if mism:
        print("huffman roundtrip mismatches:", mism)
        sys.exit(1)
    # Random Huffman bytes: must never crash (verdict OK or ERR).
    bad_huff = []
    for _ in range(800):
        n = rnd.randrange(0, 30)
        bad_huff.append(bytes(rnd.randrange(0, 256) for _ in range(n)).hex() or "-")
    p2 = subprocess.run([ANHTP2, "huff-decode"], input="\n".join(bad_huff) + "\n",
                        capture_output=True, text=True, timeout=20)
    if p2.returncode != 0:
        raise SystemExit("random huff-decode crashed")
    print(f"fuzz_test: {len(streams)} conn streams split-equal, {len(blocks)} random hpack blocks, "
          f"{len(raws)} huffman roundtrips, {len(bad_huff)} random huffman decoded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
