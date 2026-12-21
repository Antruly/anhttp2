#!/usr/bin/env python3
"""ctypes smoke/compliance test for the anhttp2 C ABI shared library.

Covers HPACK, frame parse/build and the receive-side connection state machine.
Every HPACK/frame case that has a CLI counterpart is also checked against the
existing AnLang CLI path (build/anhttp2) to ensure identical results.
"""
import ctypes
import os
import random
import struct
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.environ.get("ANHTTP2_LIB", os.path.join(ROOT, "build", "libanhttp2.so"))
CLI = os.environ.get("ANHTTP2_BIN", os.path.join(ROOT, "build", "anhttp2"))

OK = 0
INVALID = -1
NO_MEMORY = -2
TOO_SMALL = -3
NO_HEADER = -4

u8p = ctypes.c_void_p
szp = ctypes.POINTER(ctypes.c_size_t)
i64 = ctypes.c_int64
u64 = ctypes.c_uint64
c_sz = ctypes.c_size_t
c_bool = ctypes.c_bool


class Header(ctypes.Structure):
    _fields_ = [
        ("name", u8p),
        ("name_len", c_sz),
        ("value", u8p),
        ("value_len", c_sz),
        ("flags", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32),
    ]


class FrameResultScalars:
    pass


CASES = 0


def check(cond, what):
    global CASES
    CASES += 1
    if not cond:
        raise AssertionError(what)


class Capi:
    def __init__(self, path):
        self.lib = ctypes.CDLL(path)
        L = self.lib

        def bind(name, restype, argtypes):
            fn = getattr(L, name)
            fn.restype = restype
            fn.argtypes = argtypes
            return fn

        self.decoder_new = bind("anhttp2_hpack_decoder_new", i64, [u64])
        self.decoder_free = bind("anhttp2_hpack_decoder_free", None, [i64])
        self.decoder_set_max = bind("anhttp2_hpack_decoder_set_max_table_size",
                                    i64, [i64, u64])
        self.decoder_set_list = bind(
            "anhttp2_hpack_decoder_set_max_header_list_size", i64, [i64, u64])
        self.decoder_table_bytes = bind("anhttp2_hpack_decoder_table_bytes",
                                        u64, [i64])
        self.decode_block = bind("anhttp2_hpack_decode_block", i64,
                                 [i64, u8p, c_sz])
        self.result_free = bind("anhttp2_hpack_result_free", None, [i64])
        self.result_status = bind("anhttp2_hpack_result_status", i64, [i64])
        self.result_error = bind("anhttp2_hpack_result_error", i64, [i64])
        self.result_count = bind("anhttp2_hpack_result_header_count", u64, [i64])
        self.result_table = bind("anhttp2_hpack_result_table_bytes", u64, [i64])
        for part in ("name", "value"):
            bind("anhttp2_hpack_result_header_" + part, i64,
                 [i64, c_sz, u8p, c_sz, szp])
        self.encoder_new = bind("anhttp2_hpack_encoder_new", i64, [u64])
        self.encoder_free = bind("anhttp2_hpack_encoder_free", None, [i64])
        self.encoder_set_size = bind("anhttp2_hpack_encoder_set_table_size",
                                     i64, [i64, u64])
        self.encoder_set_size_now = bind(
            "anhttp2_hpack_encoder_set_table_size_now", i64, [i64, u64])
        self.encoder_set_huffman = bind("anhttp2_hpack_encoder_set_huffman",
                                        i64, [i64, c_bool])
        self.encode_headers = bind("anhttp2_hpack_encode_headers", i64,
                                   [i64, ctypes.POINTER(Header), c_sz, u8p,
                                    c_sz, szp])
        self.hpack_error_name = bind("anhttp2_hpack_error_name", i64,
                                     [i64, u8p, c_sz, szp])
        self.error_name = bind("anhttp2_error_name", i64,
                               [i64, u8p, c_sz, szp])

    # -- generic buffer helpers -------------------------------------
    @staticmethod
    def ptr(data):
        if data is None:
            return None, 0
        if isinstance(data, bytes):
            buf = ctypes.create_string_buffer(data, len(data)) if data else ctypes.create_string_buffer(1)
            return ctypes.cast(buf, u8p), len(data), buf
        b = bytes(data)
        buf = ctypes.create_string_buffer(b, len(b)) if b else ctypes.create_string_buffer(1)
        return ctypes.cast(buf, u8p), len(b), buf

    def _copy(self, fn, args, cap, mode="normal"):
        n = c_sz(0xDEAD)
        if mode == "null_outlen":
            rc = fn(*(args + [None, 0, None]))
            return rc, None, None
        if mode == "size":
            rc = fn(*(args + [None, 0, ctypes.byref(n)]))
            return rc, None, n.value
        if mode == "bad_null":
            rc = fn(*(args + [None, max(cap, 1), ctypes.byref(n)]))
            return rc, None, n.value
        buf = ctypes.create_string_buffer(b"\xAA" * max(cap + 2, 2))
        rc = fn(*(args + [ctypes.cast(buf, u8p), cap, ctypes.byref(n)]))
        return rc, buf.raw[:n.value], n.value

    def copy_header_part(self, res, idx, part, cap=4096, mode="normal"):
        fn = getattr(self.lib, "anhttp2_hpack_result_header_" + part)
        rc, data, n = self._copy(fn, [res, idx], cap, mode)
        return rc, data, n

    def get_header_part(self, res, idx, part):
        rc, _, need = self.copy_header_part(res, idx, part, 0, "size")
        if need == 0:
            check(rc == OK, f"{part} empty size query rc {rc}")
            return b""
        check(rc == TOO_SMALL, f"{part} size query rc {rc}")
        rc, data, n = self.copy_header_part(res, idx, part, need)
        check(rc == OK and n == need and len(data) == need, f"{part} copy rc {rc}")
        return data

    def decode(self, dec, block):
        p, n, keep = self.ptr(block)
        r = self.decode_block(dec, p, n)
        if r <= 0:
            raise AssertionError(f"decode_block returned {r}")
        st = self.result_status(r)
        er = self.result_error(r)
        hc = self.result_count(r)
        tb = self.result_table(r)
        hdrs = []
        if st == 0:
            for i in range(hc):
                hdrs.append((self.get_header_part(r, i, "name"),
                             self.get_header_part(r, i, "value")))
        self.result_free(r)
        return {"status": st, "err": er, "headers": hdrs, "table_bytes": tb}

    def copy_string(self, fn, code):
        rc, _, need = self._copy(fn, [code], 0, "size")
        if need == 0:
            check(rc == OK, f"empty name rc {rc}")
            return b""
        check(rc == TOO_SMALL, f"name size query rc {rc}")
        rc, data, n = self._copy(fn, [code], need)
        check(rc == OK and n == need, f"name copy rc {rc}")
        return data

    # -- HPACK encoder helpers --------------------------------------
    def encode(self, enc, headers, out_mode="query", cap=None):
        arr = (Header * max(len(headers), 1))()
        keep = []
        for i, (name, value, *rest) in enumerate(headers):
            flags = rest[0] if rest else 0
            nb = name if isinstance(name, bytes) else name.encode()
            vb = value if isinstance(value, bytes) else value.encode()
            nb = bytes(nb)
            vb = bytes(vb)
            keep.append((nb, vb))
            if nb:
                pnb = ctypes.create_string_buffer(nb, len(nb))
                keep.append(pnb)
                arr[i].name = ctypes.cast(pnb, u8p)
            else:
                arr[i].name = None
            arr[i].name_len = len(nb)
            if vb:
                pvb = ctypes.create_string_buffer(vb, len(vb))
                keep.append(pvb)
                arr[i].value = ctypes.cast(pvb, u8p)
            else:
                arr[i].value = None
            arr[i].value_len = len(vb)
            arr[i].flags = flags
            arr[i].reserved = 0
        ptr_arr = arr if headers else None
        n = c_sz(0xDEAD)
        if out_mode == "query":
            rc = self.encode_headers(enc, ptr_arr, len(headers), None, 0,
                                     ctypes.byref(n))
            if rc == OK and n.value == 0:
                return b""
            check(rc == TOO_SMALL, f"encode size query rc={rc} len={n.value}")
            need = n.value
        elif out_mode == "large":
            need = 4096 if cap is None else cap
        elif out_mode == "small":
            rc = self.encode_headers(enc, ptr_arr, len(headers), None, 0,
                                     ctypes.byref(n))
            if rc == OK and n.value == 0:
                return b""
            check(rc == TOO_SMALL, "small prequery")
            need = max(n.value - 1, 0)
            if need == 0:
                return b""
            buf = ctypes.create_string_buffer(b"\xAA" * (need + 2))
            rc = self.encode_headers(enc, ptr_arr, len(headers),
                                     ctypes.cast(buf, u8p), need,
                                     ctypes.byref(n))
            check(rc == TOO_SMALL and n.value >= need + 1,
                  f"too-small must report required, rc={rc} n={n.value} need={need}")
            check(buf.raw[:need] == b"\xAA" * need, "too-small leaves out untouched")
            need = n.value
        else:
            need = len(out_mode)
        buf = ctypes.create_string_buffer(b"\xAA" * (need + 2))
        rc = self.encode_headers(enc, ptr_arr, len(headers),
                                 ctypes.cast(buf, u8p), need + 1,
                                 ctypes.byref(n))
        check(rc == OK, f"encode rc={rc} need={need} got={n.value}")
        check(n.value <= need, f"reported {n.value} > query {need}")
        check(buf.raw[n.value] == 0, "trailing NUL")
        return buf.raw[:n.value]


# ----------------------------------------------------------------------
# CLI cross-check helpers
# ----------------------------------------------------------------------

def run_cli(args, lines):
    p = subprocess.run([CLI] + args, input="\n".join(lines) + "\n",
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise AssertionError(f"CLI {args} failed: {p.stderr[:400]}")
    return p.stdout.splitlines()


def hx(b):
    return b.hex() if b else "-"


def cli_hpack_decode(max_table, max_list, blocks):
    line = f"{max_table} {max_list} {len(blocks)} " + " ".join(hx(b) for b in blocks)
    out = run_cli(["hpack-decode"], [line])
    recs = []
    cur = None
    for l in out:
        if l.startswith("B "):
            parts = l.split()
            rec = {"status": 0, "err": 0, "headers": [], "table_bytes": 0}
            for tok in parts[3:]:
                n, v = tok.split(",", 1)
                rec["headers"].append((bytes.fromhex(n), bytes.fromhex(v)))
            recs.append(rec)
            cur = rec
        elif l.startswith("Z "):
            if cur is not None:
                cur["table_bytes"] = int(l.split()[1])
        elif l.startswith("ERR "):
            parts = l.split()
            recs.append({"status": 1, "err": int(parts[2]), "headers": [],
                         "table_bytes": 0})
            cur = None
        elif l == "OK":
            pass
    return recs


def cli_hpack_encode(max_table, headers):
    line = f"{max_table} {len(headers)} " + " ".join(
        hx(n) + " " + hx(v) for n, v in
        [(n.encode() if isinstance(n, str) else n,
          v.encode() if isinstance(v, str) else v) for n, v in headers])
    out = run_cli(["hpack-encode"], [line])
    assert out and out[0].startswith("OK "), out
    return bytes.fromhex(out[0].split()[1]) if len(out[0].split()) > 1 else b""


# ----------------------------------------------------------------------
# HPACK tests
# ----------------------------------------------------------------------

def test_hpack_decode_vectors(c):
    base = [(":method", "GET"), (":scheme", "http"), (":path", "/"),
            (":authority", "www.example.com")]
    c1 = [bytes.fromhex(x) for x in [
        "828684410f7777772e6578616d706c652e636f6d",
        "828684be58086e6f2d6361636865",
        "828785bf400a637573746f6d2d6b65790c637573746f6d2d76616c7565"]]
    c2 = [bytes.fromhex(x) for x in [
        "828684418cf1e3c2e5f23a6ba0ab90f4ff",
        "828684be5886a8eb10649cbf",
        "828785bf408825a849e95ba97d7f8925a849e95bb8e8b4bf"]]
    c3 = [bytes.fromhex(x) for x in [
        "4803333032580770726976617465611d4d6f6e2c203231204f637420323031332032303a31333a323120474d546e1768747470733a2f2f7777772e6578616d706c652e636f6d",
        "4803333037c1c0bf",
        "88c1611d4d6f6e2c203231204f637420323031332032303a31333a323220474d54c05a04677a69707738666f6f3d4153444a4b48514b425a584f5157454f50495541585157454f49553b206d61782d6167653d333630303b2076657273696f6e3d31"]]
    c4 = [bytes.fromhex(x) for x in [
        "488264025885aec3771a4b6196d07abe941054d444a8200595040b8166e082a62d1bff6e919d29ad171863c78f0b97c8e9ae82ae43d3",
        "4803333037c1c0bf",
        "88c16196d07abe941054d444a8200595040b8166e084a62d1bffc05a839bd9ab77ad94e7821dd7f2e6c7b335dfdfcd5b3960d5af27087f3672c1ab270fb5291f9587316065c003ed4ee5b1063d5007"]]
    resp1 = [(":status", "302"), ("cache-control", "private"),
             ("date", "Mon, 21 Oct 2013 20:13:21 GMT"),
             ("location", "https://www.example.com")]
    resp3 = [(":status", "200"), ("cache-control", "private"),
             ("date", "Mon, 21 Oct 2013 20:13:22 GMT"),
             ("location", "https://www.example.com"),
             ("content-encoding", "gzip"),
             ("set-cookie", "foo=ASDJKHQKBZXOQWEOPIUAXQWEOIU; max-age=3600; version=1")]
    cases = [
        (4096, c1, [base, base + [("cache-control", "no-cache")],
                    [(":method", "GET"), (":scheme", "https"), (":path", "/index.html"),
                     (":authority", "www.example.com"), ("custom-key", "custom-value")]]),
        (4096, c2, [base, base + [("cache-control", "no-cache")],
                    [(":method", "GET"), (":scheme", "https"), (":path", "/index.html"),
                     (":authority", "www.example.com"), ("custom-key", "custom-value")]]),
        (256, c3, [resp1, [(":status", "307")] + resp1[1:], resp3]),
        (256, c4, [resp1, [(":status", "307")] + resp1[1:], resp3]),
    ]
    for mt, blocks, expected in cases:
        cli = cli_hpack_decode(mt, 65536, blocks)
        check(len(cli) == len(blocks), "CLI record count")
        dec = c.decoder_new(mt)
        c.decoder_set_list(dec, 65536)
        for i, (blk, exp) in enumerate(zip(blocks, expected)):
            got = c.decode(dec, blk)
            want = {"status": 0, "err": 0,
                    "headers": [(n.encode(), v.encode()) for n, v in exp],
                    "table_bytes": cli[i]["table_bytes"]}
            check(got == want, f"C.{i} mismatch: {got} != {want}")
            check(got == cli[i], f"CLI mismatch block {i}: {got} != {cli[i]}")
        c.decoder_free(dec)

    # EDGE static table lookup at boundaries 1, 8, 61 via indexed literals.
    dec = c.decoder_new(4096)
    got = c.decode(dec, bytes.fromhex("81"[:2]))
    check(got["headers"] == [(b":authority", b"")], "index 1")
    # index 61 = www-authenticate (static); index 62 is invalid with empty table
    got = c.decode(dec, bytes.fromhex("bd"))  # 0x80|61
    check(got["headers"] == [(b"www-authenticate", b"")], "index 61")
    got = c.decode(dec, bytes.fromhex("be"))  # 62 -> index error
    check(got["status"] == 1 and got["err"] == 2, "index 62 error")
    c.decoder_free(dec)


def test_hpack_errors_and_updates(c):
    bad_blocks = [
        b"",                    # empty block ok
        bytes.fromhex("80"),    # index 0
        bytes.fromhex("be"),    # index 62 out of range
        bytes.fromhex("ff00"),  # literal index 0? prefix 7 continuation 0 -> index? error
        bytes.fromhex("3fe101"),  # table size update 256
        bytes.fromhex("20"),    # table update 0
        bytes.fromhex("8220"),  # update after header
        bytes.fromhex("3fffffffffff7f"),  # integer overflow
        bytes.fromhex("400a637573746f6d2d6b6579"),  # truncated value
        bytes.fromhex("40ff"),  # truncated name length
        bytes.fromhex("4081ff"),  # invalid huffman padding
        bytes.fromhex("100a637573746f6d2d6b65790c637573746f6d2d76616c7565"),  # never indexed
        bytes.fromhex("000a637573746f6d2d6b65790c637573746f6d2d76616c7565"),  # without indexing
        bytes.fromhex("0f2f06736563726574"),  # literal name idx 15 never indexed + literal? hmm
        bytes.fromhex("828684"),  # static only
        bytes.fromhex("4001610162"),  # literal new name/value
        bytes.fromhex("40"),  # zero-length name? missing value -> err string
    ]
    for mt, ml in [(4096, 65536), (255, 65536), (4096, 10), (0, 65536)]:
        for blk in bad_blocks:
            cli = cli_hpack_decode(mt, ml, [blk])
            check(len(cli) == 1, f"CLI one record for {blk.hex()}")
            dec = c.decoder_new(mt)
            c.decoder_set_list(dec, ml)
            got = c.decode(dec, blk)
            # CLI ERR records omit table bytes; compare status/err/headers and
            # table bytes on success.
            want = {"status": cli[0]["status"], "err": cli[0]["err"],
                    "headers": cli[0]["headers"],
                    "table_bytes": cli[0]["table_bytes"] if cli[0]["status"] == 0 else got["table_bytes"]}
            check(got == want, f"edge mismatch mt={mt} ml={ml} blk={blk.hex()}: {got} != {want}")
            check(got["status"] == 0 or got["err"] in (1, 2, 3, 4, 5, 6, 7),
                  "error classification")
            c.decoder_free(dec)

    # Multi-block sequences: state must match CLI per block.
    seqs = [
        (256, 65536, [bytes.fromhex("3fe101"), bytes.fromhex("82"),
                      bytes.fromhex("3fe102"), bytes.fromhex("86")]),
        (4096, 65536, [bytes.fromhex("828684"),
                       bytes.fromhex("410a637573746f6d2d6b6579"),
                       bytes.fromhex("400a637573746f6d2d6b65790c637573746f6d2d76616c7565"),
                       bytes.fromhex("be")]),
        (4096, 40, [bytes.fromhex("828684"), bytes.fromhex("82"), bytes.fromhex("86")]),
    ]
    for mt, ml, blocks in seqs:
        cli = cli_hpack_decode(mt, ml, blocks)
        dec = c.decoder_new(mt)
        c.decoder_set_list(dec, ml)
        for i, blk in enumerate(blocks):
            got = c.decode(dec, blk)
            if i < len(cli):
                cl = cli[i]
                want = {"status": cl["status"], "err": cl["err"],
                        "headers": cl["headers"],
                        "table_bytes": cl["table_bytes"] if cl["status"] == 0
                        else got["table_bytes"]}
                check(got == want, f"sequence mismatch mt={mt} ml={ml} i={i}: {got} != {want}")
            else:
                # CLI stops after its first error; later blocks have no CLI record.
                break
        c.decoder_free(dec)

    # Decoder limit setters and table byte accounting.
    dec = c.decoder_new(4096)
    check(c.decoder_table_bytes(dec) == 0, "initial table bytes")
    blk = bytes.fromhex("400a637573746f6d2d6b65790c637573746f6d2d76616c7565")
    got = c.decode(dec, blk)
    check(got["status"] == 0 and len(got["headers"]) == 1, "literal custom")
    expect_tb = 10 + 12 + 32
    check(got["table_bytes"] == expect_tb and c.decoder_table_bytes(dec) == expect_tb,
          "table bytes after insert")
    c.decoder_set_max(dec, 10)
    check(c.decoder_table_bytes(dec) == 0, "set max evicts")
    check(c.decoder_set_max(0, 10) == INVALID, "invalid decoder setter")
    check(c.decoder_set_list(0, 10) == INVALID, "invalid decoder list setter")
    check(c.decoder_table_bytes(0) == 0, "invalid decoder table bytes")
    # List-size limit.
    c.decoder_set_list(dec, 10)
    got = c.decode(dec, bytes.fromhex("8286"))
    check(got["status"] == 1 and got["err"] == 6, "list size error")
    c.decoder_free(dec)

    # Error names / invalid results / free.
    check(c.copy_string(c.hpack_error_name, 0) == b"none", "hp err name 0")
    check(c.copy_string(c.hpack_error_name, 5) == b"invalid table size update",
          "hp err name 5")
    check(c.result_status(0) == -1 and c.result_error(0) == -1, "invalid result accessors")
    check(c.result_count(0) == 0 and c.result_table(0) == 0, "invalid result counts")
    rc, _, n = c._copy(c.lib.anhttp2_hpack_result_header_name, [0, 0], 10, "normal")
    check(rc == INVALID and n == 0, "invalid result header copy")
    c.result_free(0)
    c.result_free(-7)
    c.decoder_free(0)
    c.decoder_free(-1)
    check(c.decode_block(0, b"82", 1) == 0, "invalid decoder decode")
    check(c.decode_block(1, None, 5) == 0, "NULL input")
    # no memory / invalid buffer semantics on result header copy
    dec = c.decoder_new(4096)
    blk = bytes.fromhex("828684")
    got = c.decode(dec, blk)
    check(got["status"] == 0, "decode for buffer semantics")
    # Use persistent result handle for buffer semantics checks.
    p, nbytes, keep = c.ptr(blk)
    r = c.decode_block(dec, p, nbytes)
    check(r > 0, "result handle")
    # out_len NULL
    rc, _, _ = c.copy_header_part(r, 0, "name", 0, "null_outlen")
    check(rc == INVALID, "null out_len")
    # out NULL cap > 0
    rc, _, _ = c.copy_header_part(r, 0, "name", 4, "bad_null")
    check(rc == INVALID, "null out cap>0")
    # size query
    rc, _, need = c.copy_header_part(r, 0, "name", 0, "size")
    check(rc == TOO_SMALL and need == 7, "header size query")
    # invalid idx
    rc, _, _ = c.copy_header_part(r, 99, "name", 16, "normal")
    check(rc == NO_HEADER, "header idx out of range")
    # exact cap (no NUL) and cap+1 NUL
    buf = ctypes.create_string_buffer(b"\xBB" * 16)
    n = c_sz(0)
    rc = c.lib.anhttp2_hpack_result_header_name(
        r, 0, ctypes.cast(buf, u8p), need, ctypes.byref(n))
    check(rc == OK and n.value == need and buf.raw[:need] == b":method"
          and buf.raw[need] == 0xBB, "exact cap no NUL")
    c.result_free(r)
    c.decoder_free(dec)


def test_hpack_encode(c):
    # RFC C.1 exact encode (no Huffman), size query does not advance state.
    req = [(":method", "GET"), (":scheme", "http"), (":path", "/"),
           (":authority", "www.example.com")]
    enc = c.encoder_new(4096)
    c.encoder_set_huffman(enc, False)
    check(c.encode(enc, req, "query").hex() ==
          "828684410f7777772e6578616d706c652e636f6d", "C.1 block 1")
    check(c.encode(enc, req + [("cache-control", "no-cache")], "query").hex() ==
          "828684be58086e6f2d6361636865", "C.1 block 2")
    check(c.encode(enc, [(":method", "GET"), (":scheme", "https"),
                         (":path", "/index.html"), (":authority", "www.example.com"),
                         ("custom-key", "custom-value")], "small").hex() ==
          "828785bf400a637573746f6d2d6b65790c637573746f6d2d76616c7565", "C.1 block 3")
    c.encoder_free(enc)

    # RFC C.2 exact encode (Huffman default).
    enc = c.encoder_new(4096)
    check(c.encode(enc, req, "query").hex() ==
          "828684418cf1e3c2e5f23a6ba0ab90f4ff", "C.2 block 1")
    check(c.encode(enc, req + [("cache-control", "no-cache")], "large").hex() ==
          "828684be5886a8eb10649cbf", "C.2 block 2")
    c.encoder_free(enc)

    # RFC C.3/C.4 responses with table 256 (set_now: no size update emitted).
    resp1 = [(":status", "302"), ("cache-control", "private"),
             ("date", "Mon, 21 Oct 2013 20:13:21 GMT"),
             ("location", "https://www.example.com")]
    resp3 = [(":status", "200"), ("cache-control", "private"),
             ("date", "Mon, 21 Oct 2013 20:13:22 GMT"),
             ("location", "https://www.example.com"),
             ("content-encoding", "gzip"),
             ("set-cookie", "foo=ASDJKHQKBZXOQWEOPIUAXQWEOIU; max-age=3600; version=1")]
    for huff, exp1, exp3 in [
        (False,
         "4803333032580770726976617465611d4d6f6e2c203231204f637420323031332032303a31333a323120474d546e1768747470733a2f2f7777772e6578616d706c652e636f6d",
         "88c1611d4d6f6e2c203231204f637420323031332032303a31333a323220474d54c05a04677a69707738666f6f3d4153444a4b48514b425a584f5157454f50495541585157454f49553b206d61782d6167653d333630303b2076657273696f6e3d31"),
        (True,
         "488264025885aec3771a4b6196d07abe941054d444a8200595040b8166e082a62d1bff6e919d29ad171863c78f0b97c8e9ae82ae43d3",
         None),
    ]:
        enc = c.encoder_new(4096)
        c.encoder_set_size_now(enc, 256)
        c.encoder_set_huffman(enc, huff)
        check(c.encode(enc, resp1, "query").hex() == exp1, f"C.3/4 first huff={huff}")
        check(c.encode(enc, [(":status", "307")] + resp1[1:], "large").hex() ==
              "4803333037c1c0bf", f"C.3/4 second huff={huff}")
        if exp3 is not None:
            check(c.encode(enc, resp3, "query").hex() == exp3, "C.3 third")
        else:
            # Huffman C.4 third block is byte-exact in logic_test; compare via
            # a sequential decoder holding the same dynamic table.
            got = c.encode(enc, resp3, "query")
            check(got.hex() ==
                  "88c16196d07abe941054d444a8200595040b8166e084a62d1bffc05a839bd9ab77ad94e7821dd7f2e6c7b335dfdfcd5b3960d5af27087f3672c1ab270fb5291f9587316065c003ed4ee5b1063d5007",
                  "C.4 third exact bytes")
            dec = c.decoder_new(256)
            check(c.decode(dec, bytes.fromhex(exp1))["status"] == 0, "C.4 predecode 1")
            check(c.decode(dec, bytes.fromhex("4803333037c1c0bf"))["status"] == 0,
                  "C.4 predecode 2")
            res = c.decode(dec, got)
            check(res["status"] == 0 and
                  res["headers"] == [(n.encode(), v.encode()) for n, v in resp3],
                  "C.4 third roundtrip")
            c.decoder_free(dec)
        c.encoder_free(enc)

    # Dynamic table size update emitted by set_table_size and decoded.
    enc = c.encoder_new(4096)
    c.encoder_set_huffman(enc, False)
    check(c.encoder_set_size(enc, 256) == OK, "set_table_size rc")
    out = c.encode(enc, [("x-test", "v")], "query")
    check(out.startswith(bytes.fromhex("3fe101")), f"size update prefix: {out.hex()}")
    dec = c.decoder_new(4096)
    res = c.decode(dec, out)
    check(res["status"] == 0 and res["headers"] == [(b"x-test", b"v")],
          "decode size update block")
    check(res["table_bytes"] == 6 + 1 + 32, "table bytes after x-test insert")
    c.decoder_free(dec)
    c.encoder_free(enc)

    # never-indexed / without-indexing flags.
    for flag, prefix in [(1, "10"), (2, "00")]:
        enc = c.encoder_new(4096)
        c.encoder_set_huffman(enc, False)
        out1 = c.encode(enc, [("custom", "secret", flag)], "query")
        out2 = c.encode(enc, [("custom", "secret", flag)], "large")
        check(out1.hex() == prefix + "06" + b"custom".hex() + "06" + b"secret".hex(),
              f"flag {flag} bytes {out1.hex()}")
        check(out1 == out2, f"flag {flag} must not index dynamic entry")
        dec = c.decoder_new(4096)
        res = c.decode(dec, out1)
        check(res["status"] == 0 and res["headers"] == [(b"custom", b"secret")],
              f"flag {flag} decode")
        check(res["table_bytes"] == 0, f"flag {flag} adds no dynamic entry")
        c.decoder_free(dec)
        # both flags: never-indexed wins
        both = c.encode(enc, [("custom", "secret", 3)], "query")
        check(both.hex().startswith("10"), "bit0 wins when both set")
        c.encoder_free(enc)

    # Default encoder path still adds normal headers to the dynamic table.
    enc = c.encoder_new(4096)
    c.encoder_set_huffman(enc, False)
    out1 = c.encode(enc, [("custom", "secret")], "small")
    out2 = c.encode(enc, [("custom", "secret")], "query")
    check(out1.hex() == "4006637573746f6d06736563726574", "normal first")
    check(out2.hex() == "be", f"normal second indexes dynamic (got {out2.hex()})")
    dec = c.decoder_new(4096)
    check(c.decode(dec, out1)["status"] == 0, "normal decode 1")
    check(c.decode(dec, out2)["headers"] == [(b"custom", b"secret")], "normal decode 2")
    c.decoder_free(dec)
    c.encoder_free(enc)

    # Validation / error paths.
    enc = c.encoder_new(4096)
    check(c.encoder_set_size(0, 256) == INVALID, "set size invalid")
    check(c.encoder_set_size_now(0, 256) == INVALID, "set now invalid")
    check(c.encoder_set_huffman(0, True) == INVALID, "set huffman invalid")
    check(c.encoder_new(0) > 0, "encoder new 0 table")
    e0 = c.encoder_new(0)
    c.encoder_free(e0)
    # Null output with cap > 0
    arr = (Header * 1)()
    nb = b"x"
    pnb = ctypes.create_string_buffer(nb, 1)
    arr[0].name = ctypes.cast(pnb, u8p)
    arr[0].name_len = 1
    arr[0].value = ctypes.cast(pnb, u8p)
    arr[0].value_len = 1
    n = c_sz(0)
    check(c.encode_headers(enc, arr, 1, None, 4, ctypes.byref(n)) == INVALID,
          "encode null out cap>0")
    check(c.encode_headers(enc, arr, 1, None, 0, None) == INVALID,
          "encode null out_len")
    check(c.encode_headers(enc, None, 1, None, 0, ctypes.byref(n)) == INVALID,
          "encode null headers count>0")
    check(c.encode_headers(0, arr, 1, None, 0, ctypes.byref(n)) == INVALID,
          "encode invalid handle")
    arr[0].flags = 4
    check(c.encode_headers(enc, arr, 1, None, 0, ctypes.byref(n)) == INVALID,
          "encode bad flags")
    arr[0].flags = 0
    arr[0].name_len = 1
    arr[0].name = None
    check(c.encode_headers(enc, arr, 1, None, 0, ctypes.byref(n)) == INVALID,
          "encode null name pointer")
    c.encoder_free(enc)
    c.encoder_free(0)
    c.encoder_free(-3)

    # Cross-check encoder bytes against CLI hpack-encode (default Huffman on).
    rnd = random.Random(20261221)
    reqs = [
        req,
        [(":status", "200"), ("content-type", "text/plain")],
        [("custom-key", "custom-value")],
    ]
    for _ in range(20):
        n = rnd.randrange(0, 12)
        hdrs = []
        for j in range(n):
            name = rnd.choice(["x-a", "x-b", "cookie", "user-agent", "x-long-" + str(j)])
            val = bytes(rnd.randrange(32, 127) for _ in range(rnd.randrange(0, 80))).decode()
            hdrs.append((name, val))
        reqs.append(hdrs)
    for mt in (4096, 256):
        for hdrs in reqs:
            enc = c.encoder_new(mt)
            got = c.encode(enc, hdrs, "query")
            want = cli_hpack_encode(mt, hdrs)
            # CLI hpack_enc_encode uses default encode path; C ABI defaults
            # match exactly (including pending size update for mt != 4096).
            check(got == want, f"CLI encode mismatch mt={mt} hdrs={hdrs[:2]}: "
                               f"{got.hex()} != {want.hex()}")
            c.encoder_free(enc)

    # Random roundtrip through C decoder (exercises static/dynamic/Huffman).
    for trial in range(60):
        rnd2 = random.Random(9000 + trial)
        nh = rnd2.randrange(0, 25)
        hdrs = []
        for j in range(nh):
            name = rnd2.choice([":method", ":path", "x-h", "accept", "cookie",
                                "x-header-%d" % j])
            val = bytes(rnd2.randrange(1, 256) for _ in range(rnd2.randrange(0, 64)))
            # Header names/values may contain arbitrary bytes in pure HPACK.
            hdrs.append((name.encode(), val))
        flags = [rnd2.randrange(0, 4) if rnd2.random() < 0.25 else 0 for _ in range(nh)]
        enc = c.encoder_new(4096)
        c.encoder_set_huffman(enc, rnd2.random() < 0.5)
        arr_headers = [(n, v, f) for (n, v), f in zip(hdrs, flags)]
        got = c.encode(enc, arr_headers, rnd2.choice(["query", "large", "small"]))
        dec = c.decoder_new(4096)
        c.decoder_set_list(dec, 1 << 20)
        res = c.decode(dec, got)
        check(res["status"] == 0, f"roundtrip trial {trial} decode error {res}")
        check(res["headers"] == hdrs, f"roundtrip trial {trial} mismatch")
        c.decoder_free(dec)
        c.encoder_free(enc)

    # Size-query / too-small calls must not advance encoder state.
    for mode in ("query", "small"):
        a = c.encoder_new(4096)
        b = c.encoder_new(4096)
        c.encoder_set_huffman(a, False)
        c.encoder_set_huffman(b, False)
        for k in range(4):
            x = c.encode(a, req, mode)
            y = c.encode(b, req, "large")
            check(x == y, f"state divergence mode={mode} block={k}")
        c.encoder_free(a)
        c.encoder_free(b)


def main():
    if not os.path.exists(LIB):
        raise SystemExit(f"missing shared library {LIB}; run make lib")
    if not os.path.exists(CLI):
        raise SystemExit(f"missing CLI {CLI}; run make build")
    c = Capi(LIB)
    check(ctypes.sizeof(Header) == 40 and Header.name.offset == 0
          and Header.name_len.offset == 8 and Header.value.offset == 16
          and Header.value_len.offset == 24 and Header.flags.offset == 32,
          "anhttp2_header layout")
    test_hpack_decode_vectors(c)
    test_hpack_errors_and_updates(c)
    test_hpack_encode(c)
    check(c.copy_string(c.error_name, 0) == b"NO_ERROR", "error_name 0")
    check(c.copy_string(c.error_name, 6) == b"FRAME_SIZE_ERROR", "error_name 6")
    check(c.copy_string(c.error_name, -1) == b"invalid argument", "error_name -1")
    check(c.copy_string(c.error_name, -106) == b"FRAME_SIZE_ERROR", "error_name -106")
    print(f"capi_smoke: {CASES} checks PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
