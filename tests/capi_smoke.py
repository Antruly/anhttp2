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

        # frame parse
        self.frame_parse = bind("anhttp2_frame_parse", i64,
                                [u8p, c_sz, u64, u64])
        self.frame_result_free = bind("anhttp2_frame_result_free", None, [i64])
        self.frame_status = bind("anhttp2_frame_status", i64, [i64])
        self.frame_need = bind("anhttp2_frame_need", u64, [i64])
        self.frame_error_code = bind("anhttp2_frame_error_code", u64, [i64])
        self.frame_error_stream = bind("anhttp2_frame_error_stream", u64, [i64])
        for name in ("type", "flags", "stream_id", "length", "consumed",
                     "payload_off", "payload_len", "data_off", "data_len",
                     "pad_len", "has_priority", "exclusive", "dependency",
                     "weight", "rst_code", "last_stream", "promised_stream",
                     "ping_opaque", "setting_count"):
            setattr(self, "frame_" + name,
                    bind("anhttp2_frame_" + name, u64, [i64]))
        self.frame_setting_id = bind("anhttp2_frame_setting_id", u64, [i64, c_sz])
        self.frame_setting_value = bind("anhttp2_frame_setting_value", u64,
                                        [i64, c_sz])
        self.frame_payload = bind("anhttp2_frame_payload", i64,
                                  [i64, u8p, c_sz, szp])
        self.frame_data = bind("anhttp2_frame_data", i64,
                               [i64, u8p, c_sz, szp])

        # frame builders
        self.frame_header_build = bind(
            "anhttp2_frame_header_build", i64,
            [u64, u64, u64, u64, u8p, c_sz, szp])
        self.frame_build = bind(
            "anhttp2_frame_build", i64,
            [u64, u64, u64, u8p, c_sz, u8p, c_sz, szp])
        self.frame_build_data = bind(
            "anhttp2_frame_build_data", i64,
            [u64, c_bool, c_bool, u64, u8p, c_sz, u64, u8p, c_sz, szp])
        self.frame_build_headers = bind(
            "anhttp2_frame_build_headers", i64,
            [u64, c_bool, c_bool, c_bool, u64, c_bool, c_bool, u64, u64,
             u8p, c_sz, u64, u8p, c_sz, szp])
        self.frame_build_priority = bind(
            "anhttp2_frame_build_priority", i64,
            [u64, c_bool, u64, u64, u8p, c_sz, szp])
        self.frame_build_rst_stream = bind(
            "anhttp2_frame_build_rst_stream", i64,
            [u64, u64, u8p, c_sz, szp])
        self.frame_build_settings = bind(
            "anhttp2_frame_build_settings", i64,
            [c_bool, u8p, c_sz, u64, u64, u8p, c_sz, szp])
        self.frame_build_push_promise = bind(
            "anhttp2_frame_build_push_promise", i64,
            [u64, c_bool, c_bool, u64, u64, u8p, c_sz, u64, u8p, c_sz, szp])
        self.frame_build_ping = bind(
            "anhttp2_frame_build_ping", i64,
            [c_bool, u64, u8p, c_sz, szp])
        self.frame_build_goaway = bind(
            "anhttp2_frame_build_goaway", i64,
            [u64, u64, u8p, c_sz, u64, u8p, c_sz, szp])
        self.frame_build_window_update = bind(
            "anhttp2_frame_build_window_update", i64,
            [u64, u64, u8p, c_sz, szp])
        self.frame_build_continuation = bind(
            "anhttp2_frame_build_continuation", i64,
            [u64, c_bool, u8p, c_sz, u64, u8p, c_sz, szp])
        self.frame_build_unknown = bind(
            "anhttp2_frame_build_unknown", i64,
            [u64, u64, u64, u8p, c_sz, u64, u8p, c_sz, szp])

        # connection
        self.conn_new = bind(
            "anhttp2_conn_new", i64,
            [u64, u64, u64, u64, u64])
        self.conn_free = bind("anhttp2_conn_free", None, [i64])
        self.conn_set_local_settings = bind(
            "anhttp2_conn_set_local_settings", i64,
            [i64, u64, u64, u64, u64])
        self.conn_preface = bind("anhttp2_conn_preface", i64, [u8p, c_sz, szp])
        self.conn_feed = bind(
            "anhttp2_conn_feed", i64, [i64, u8p, c_sz, szp, szp, szp])
        self.conn_event_count = bind("anhttp2_conn_event_count", u64, [i64])
        self.conn_event_type = bind("anhttp2_conn_event_type", i64, [i64, c_sz])
        for name in ("stream", "flags", "len", "aux1", "aux2", "aux3"):
            setattr(self, "conn_event_" + name,
                    bind("anhttp2_conn_event_" + name, u64, [i64, c_sz]))
        self.conn_event_data = bind(
            "anhttp2_conn_event_data", i64, [i64, c_sz, u8p, c_sz, szp])
        self.conn_event_header_count = bind(
            "anhttp2_conn_event_header_count", u64, [i64, c_sz])
        self.conn_event_header_name = bind(
            "anhttp2_conn_event_header_name", i64,
            [i64, c_sz, c_sz, u8p, c_sz, szp])
        self.conn_event_header_value = bind(
            "anhttp2_conn_event_header_value", i64,
            [i64, c_sz, c_sz, u8p, c_sz, szp])
        self.conn_event_setting_count = bind(
            "anhttp2_conn_event_setting_count", u64, [i64, c_sz])
        self.conn_event_setting_id = bind(
            "anhttp2_conn_event_setting_id", u64, [i64, c_sz, c_sz])
        self.conn_event_setting_value = bind(
            "anhttp2_conn_event_setting_value", u64, [i64, c_sz, c_sz])
        self.conn_event_ping_opaque = bind(
            "anhttp2_conn_event_ping_opaque", u64, [i64, c_sz])
        self.conn_stream_state = bind(
            "anhttp2_conn_stream_state", i64, [i64, u64])
        self.conn_peer_window = bind(
            "anhttp2_conn_peer_window", i64, [i64, u64])
        self.conn_begin_stream = bind(
            "anhttp2_conn_begin_stream", u64, [i64])
        self.conn_window_update_local = bind(
            "anhttp2_conn_window_update_local", i64, [i64, u64, u64])

    # -- frame helpers ----------------------------------------------

    def frame_parse_one(self, data, max_frame_size=16384, role=1):
        p, n, keep = self.ptr(data)
        r = self.frame_parse(p, n, max_frame_size, role)
        if r <= 0:
            raise AssertionError(f"frame_parse returned {r}")
        d = {
            "status": self.frame_status(r),
            "need": self.frame_need(r),
            "err_code": self.frame_error_code(r),
            "err_stream": self.frame_error_stream(r),
            "frame_type": self.frame_type(r),
            "flags": self.frame_flags(r),
            "stream": self.frame_stream_id(r),
            "length": self.frame_length(r),
            "consumed": self.frame_consumed(r),
            "payload_off": self.frame_payload_off(r),
            "payload_len": self.frame_payload_len(r),
            "data_off": self.frame_data_off(r),
            "data_len": self.frame_data_len(r),
            "pad_len": self.frame_pad_len(r),
            "has_priority": self.frame_has_priority(r),
            "exclusive": self.frame_exclusive(r),
            "dependency": self.frame_dependency(r),
            "weight": self.frame_weight(r),
            "code": self.frame_rst_code(r),
            "last_stream": self.frame_last_stream(r),
            "promised": self.frame_promised_stream(r),
            "opaque": self.frame_ping_opaque(r),
            "setting_count": self.frame_setting_count(r),
        }
        # payload/data copy accessors
        for kind, offk, lenk in (("payload", "payload_off", "payload_len"),
                                 ("data", "data_off", "data_len")):
            fn = getattr(self.lib, "anhttp2_frame_" + kind)
            rc, _, need = self._copy(fn, [r], 0, "size")
            if need == 0:
                check(rc == OK, f"frame {kind} empty size query")
                d[kind] = b""
            else:
                check(rc == TOO_SMALL, f"frame {kind} size query")
                buf = ctypes.create_string_buffer(b"\xAA" * (need + 2))
                n = c_sz(0)
                rc = fn(r, ctypes.cast(buf, u8p), need + 1, ctypes.byref(n))
                check(rc == OK and n.value == need, f"frame {kind} copy")
                check(buf.raw[need] == 0, f"frame {kind} NUL")
                d[kind] = buf.raw[:need]
        st = d["status"]
        if st in (0, 1, 3):
            raw = bytes(data)
            check(d["payload_off"] + d["payload_len"] <= len(raw),
                  "payload span in input")
            check(d["payload"] ==
                  raw[d["payload_off"]:d["payload_off"] + d["payload_len"]],
                  "payload copy matches input")
            if st == 1:
                check(d["data"] == raw[d["data_off"]:d["data_off"] + d["data_len"]],
                      "data copy matches input")
            if d["setting_count"]:
                for i in range(d["setting_count"]):
                    p = d["payload_off"] + i * 6
                    sid = struct.unpack(">H", raw[p:p + 2])[0]
                    val = struct.unpack(">I", raw[p + 2:p + 6])[0]
                    check(self.frame_setting_id(r, i) == sid, "setting id")
                    check(self.frame_setting_value(r, i) == val, "setting value")
                check(self.frame_setting_id(r, d["setting_count"]) == 0,
                      "setting id out of range")
        d["_handle"] = r
        return d

    def frame_free(self, d):
        self.frame_result_free(d.pop("_handle"))

    def frame_build_call(self, fn, args, cap=None, mode="query"):
        n = c_sz(0xDEAD)
        if mode in ("query", "exact", "too_small"):
            rc = fn(*(args + [None, 0, ctypes.byref(n)]))
            if rc == OK and n.value == 0:
                return rc, b""
            if rc != TOO_SMALL:
                return rc, None
            need = n.value
            if mode == "too_small":
                if need <= 1:
                    return TOO_SMALL, b""
                buf = ctypes.create_string_buffer(b"\xAA" * (need + 2))
                rc = fn(*(args + [ctypes.cast(buf, u8p), need - 1,
                                  ctypes.byref(n)]))
                check(rc == TOO_SMALL and n.value == need,
                      "too-small required")
                check(buf.raw[:need - 1] == b"\xAA" * (need - 1),
                      "too-small untouched")
                return rc, b""
            outcap = need if mode == "exact" else need + 1
        else:
            need = cap if cap is not None else 4096
            outcap = need
        buf = ctypes.create_string_buffer(b"\xAA" * (max(need, outcap) + 2))
        rc = fn(*(args + [ctypes.cast(buf, u8p), outcap, ctypes.byref(n)]))
        if rc != OK:
            return rc, None
        data = buf.raw[:n.value]
        if mode == "exact":
            check(n.value == need and buf.raw[n.value] == 0xAA,
                  "exact cap no NUL")
        else:
            check(buf.raw[n.value] == 0, "builder trailing NUL")
        return rc, data

    # -- connection helpers -----------------------------------------
    def conn_feed_call(self, conn, data):
        p, n, keep = self.ptr(data)
        consumed = c_sz(0xDEAD)
        errc = c_sz(0xDEAD)
        sid = c_sz(0xDEAD)
        st = self.conn_feed(conn, p, n, ctypes.byref(consumed),
                            ctypes.byref(errc), ctypes.byref(sid))
        return st, consumed.value, errc.value, sid.value

    def _copy_conn_string(self, fn, args, cap=4096):
        n = c_sz(0)
        rc = fn(*(args + [None, 0, ctypes.byref(n)]))
        if rc == OK and n.value == 0:
            return rc, b""
        if rc != TOO_SMALL:
            return rc, None
        need = n.value
        if cap is not None and cap < need:
            buf = ctypes.create_string_buffer(b"\xAA" * (need + 2))
            rc = fn(*(args + [ctypes.cast(buf, u8p), cap, ctypes.byref(n)]))
            check(rc == TOO_SMALL and n.value == need and
                  buf.raw[:cap] == b"\xAA" * cap, "conn copy too small")
            return rc, None
        buf = ctypes.create_string_buffer(b"\xAA" * (need + 2))
        rc = fn(*(args + [ctypes.cast(buf, u8p), need + 1, ctypes.byref(n)]))
        check(rc == OK and n.value == need and buf.raw[need] == 0,
              f"conn copy rc={rc} n={n.value} need={need}")
        return rc, buf.raw[:need]

    def conn_events(self, conn):
        evs = []
        for i in range(self.conn_event_count(conn)):
            t = self.conn_event_type(conn, i)
            ev = {
                "type": t,
                "stream": self.conn_event_stream(conn, i),
                "flags": self.conn_event_flags(conn, i),
                "aux1": self.conn_event_aux1(conn, i),
                "aux2": self.conn_event_aux2(conn, i),
                "aux3": self.conn_event_aux3(conn, i),
                "len": self.conn_event_len(conn, i),
            }
            if t in (1, 8, 10):
                _, data = self._copy_conn_string(
                    self.conn_event_data, [conn, i])
                ev["data"] = data
            if t in (2, 6):
                hc = self.conn_event_header_count(conn, i)
                hdrs = []
                for j in range(hc):
                    _, n = self._copy_conn_string(
                        self.conn_event_header_name, [conn, i, j])
                    _, v = self._copy_conn_string(
                        self.conn_event_header_value, [conn, i, j])
                    hdrs.append((n, v))
                ev["headers"] = hdrs
            if t == 5:
                sc = self.conn_event_setting_count(conn, i)
                settings = []
                for j in range(sc):
                    settings.append((self.conn_event_setting_id(conn, i, j),
                                     self.conn_event_setting_value(conn, i, j)))
                ev["settings"] = settings
            if t == 7:
                ev["opaque"] = self.conn_event_ping_opaque(conn, i)
            evs.append(ev)
        return evs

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



def frame_cli_record(line):
    out = run_cli(["frame"], [line])
    assert len(out) == 1, (line, out)
    l = out[0].split()
    if l[0] == "INC":
        return {"status": 0, "need": int(l[1])}
    if l[0] == "CERR":
        return {"status": 2, "err_code": int(l[1])}
    if l[0] == "SERR":
        return {"status": 3, "err_stream": int(l[1]), "err_code": int(l[2])}
    assert l[0] == "FRAME", out
    vals = [int(x) for x in l[1:]]
    names = ["frame_type", "flags", "stream", "length", "payload_off",
             "payload_len", "data_off", "data_len", "pad_len", "has_priority",
             "exclusive", "dependency", "weight", "code", "last_stream",
             "promised", "opaque", "setting_count"]
    rec = {"status": 1}
    rec.update(dict(zip(names, vals)))
    return rec


def gen_frame_cases():
    def fr(t, fl, st, pl=b""):
        return (struct.pack(">I", len(pl))[1:] + bytes([t, fl]) +
                struct.pack(">I", st) + pl).hex()
    cases = [
        fr(0, 0, 1, b"abc"), fr(0, 1, 1, b""), fr(0, 8, 1, b"\x02a\0\0"),
        fr(0, 8, 1, b""), fr(0, 8, 1, b"\x03\0\0"), fr(0, 8, 1, b"\x00"),
        fr(0, 0, 0, b"x"), fr(0, 0, 1, b"\xff" * 200),
        fr(1, 5, 1, b"\x82\x86"), fr(1, 0x20, 1, b"\0\0\0\0\x0f"),
        fr(1, 0x20, 1, b"\0\0\0"), fr(1, 0x28, 1, b"\x01\x80\0\0\x03\x0f\x82\0"),
        fr(1, 0x28, 1, b"\x01\0\0\0\0\0"), fr(1, 0, 0, b""),
        fr(1, 0, 1, b"\0\0\0\x01\x10"), fr(1, 0, 1, b"\0\0\0\x02\x10"),
        fr(2, 0, 3, b"\0\0\0\x01\x10"), fr(2, 0, 3, b"\0\0\0\x01"),
        fr(2, 0, 0, b"\0\0\0\x01\x10"), fr(2, 0, 3, b"\0\0\0\x03\x10"),
        fr(3, 0, 9, b"\0\0\0\x08"), fr(3, 0, 0, b"\0\0\0\x08"),
        fr(3, 0, 9, b"\0\0\x08"),
        fr(4, 0, 0, b"\0\x03\0\0\0\x64\0\x04\0\0\xff\xff\x12\x34\0\0\0\x07"),
        fr(4, 1, 0, b""), fr(4, 1, 0, b"\0\x03\0\0\0\x64"),
        fr(4, 0, 0, b"\0\x03\0\0\0"), fr(4, 0, 0, b"\0\x03\0\0\0\x02"),
        fr(4, 0, 0, b"\0\x04\0\x00\x80\0\0\0"), fr(4, 0, 1, b"\0\x03\0\0\0\x64"),
        fr(5, 4, 1, b"\0\0\0\x02\x82"), fr(5, 0, 1, b"\0\0\0"),
        fr(5, 8, 1, b"\x01\0\0\0\x02"), fr(5, 8, 1, b"\x01\0\0\0\x02\0"),
        fr(5, 8, 1, b"\xff\0\0\0\x02\0"),
        fr(6, 1, 0, b"\x01\x02\x03\x04\x05\x06\x07\x08"), fr(6, 0, 0, b"1234567"),
        fr(6, 0, 1, b"12345678"), fr(6, 0, 0, b"12345678"),
        fr(7, 0, 0, b"\0\0\0\x05\0\0\0\x0bbye"), fr(7, 0, 0, b"\0\0\0\x05\0\0\0"),
        fr(7, 0, 3, b"\0\0\0\x05\0\0\0\0"), fr(7, 0, 0, b"\x80\0\0\x05\0\0\0\x01"),
        fr(8, 0, 0, b"\x7f\xff\xff\xff"), fr(8, 0, 5, b"\0\0\0\0"),
        fr(8, 0, 0, b"\x80\0\0\0"), fr(8, 0, 5, b"\0\0\0\0\0"),
        fr(8, 0, 0, b"\0\0\0\x01"),
        fr(9, 4, 1, b"\x84"), fr(9, 0, 0, b""), fr(9, 0, 1, b"abc"),
        fr(0xfa, 0x33, 0, b"ext"), fr(0x0a, 0xff, 7, b"x" * 5),
        "ffffffff0000000000", "",
    ]
    # truncations
    base_hex = list(cases[:42])
    for h in base_hex:
        b = bytes.fromhex(h)
        for k in (0, 1, 4, 8, 9, max(0, len(b) - 1)):
            if k < len(b):
                cases.append(b[:k].hex())
    # length above max frame size (max=16384)
    cases.append(fr(0, 0, 1, b"x" * 16385))
    # random frames/mutations (deterministic)
    rnd = random.Random(12345)
    for _ in range(80):
        t = rnd.randrange(0, 12)
        fl = rnd.randrange(0, 256)
        st = 0 if t in (4, 6, 7) and rnd.random() < 0.7 else rnd.randrange(0, 1 << 20)
        n = rnd.randrange(0, 40)
        pl = bytes(rnd.randrange(0, 256) for _ in range(n))
        cases.append(fr(t, fl, st, pl))
    for _ in range(80):
        b = bytearray(bytes.fromhex(rnd.choice(base_hex)))
        if not b:
            continue
        op = rnd.randrange(0, 4)
        if op == 0:
            b[rnd.randrange(0, len(b))] ^= 1 << rnd.randrange(0, 8)
        elif op == 1:
            b = b[:rnd.randrange(0, len(b) + 1)]
        elif op == 2:
            b += bytes(rnd.randrange(0, 256) for _ in range(rnd.randrange(1, 8)))
        else:
            L = rnd.randrange(0, 300)
            if len(b) >= 3:
                b[0], b[1], b[2] = (L >> 16) & 255, (L >> 8) & 255, L & 255
        cases.append(bytes(b).hex())
    return cases


def test_frames_parse(c):
    cases = gen_frame_cases()
    # Run CLI in batches for all cases (max 16384 both roles where relevant)
    for role in (1, 0):
        lines = [f"16384 {role} {h if h else '-'}" for h in cases]
        out = run_cli(["frame"], lines)
        check(len(out) == len(cases), "CLI frame line count")
        for h, line in zip(cases, out):
            rec = {}
            l = line.split()
            if l[0] == "INC":
                rec = {"status": 0, "need": int(l[1])}
            elif l[0] == "CERR":
                rec = {"status": 2, "err_code": int(l[1])}
            elif l[0] == "SERR":
                rec = {"status": 3, "err_stream": int(l[1]), "err_code": int(l[2])}
            else:
                assert l[0] == "FRAME", line
                vals = [int(x) for x in l[1:]]
                names = ["frame_type", "flags", "stream", "length",
                         "payload_off", "payload_len", "data_off", "data_len",
                         "pad_len", "has_priority", "exclusive", "dependency",
                         "weight", "code", "last_stream", "promised",
                         "opaque", "setting_count"]
                rec = dict(zip(names, vals))
                rec["status"] = 1
            data = bytes.fromhex(h) if h else b""
            got = c.frame_parse_one(data, 16384, role)
            for key, val in rec.items():
                check(got[key] == val,
                      f"frame role={role} case={h[:32]} {key}: {got[key]} != {val}")
            if rec["status"] == 1:
                check(got["consumed"] == 9 + got["length"], "consumed")
            elif rec["status"] == 3:
                plen = int.from_bytes(data[:3], "big")
                check(got["consumed"] == 9 + plen, "stream-error consumed")
            else:
                check(got["consumed"] == 0, "consumed 0 on non-frame")
            c.frame_free(got)
    # Invalid arguments and invalid-handle accessors.
    check(c.frame_parse(None, 3, 16384, 1) == 0, "frame null input len>0")
    check(c.frame_parse(None, 0, 16384, 1) > 0, "frame null input len0 ok")
    r0 = c.frame_parse(None, 0, 16384, 1)
    check(c.frame_status(r0) == 0 and c.frame_need(r0) == 9, "empty incomplete")
    c.frame_result_free(r0)
    check(c.frame_parse(b"x", 1, 16384, 2) == 0, "invalid role")
    check(c.frame_status(0) == -1, "invalid frame status")
    check(c.frame_need(0) == 0 and c.frame_length(0) == 0, "invalid frame scalar")
    check(c.frame_setting_id(0, 0) == 0, "invalid setting id")
    check(c.frame_setting_value(0, 0) == 0, "invalid setting value")
    rc, _, n = c._copy(c.lib.anhttp2_frame_payload, [0], 4, "normal")
    check(rc == INVALID, "invalid frame payload copy")
    c.frame_result_free(0)
    c.frame_result_free(-5)


def test_frames_build(c):
    # Header builder.
    rc, data = c.frame_build_call(c.frame_header_build, [9, 1, 5, 3])
    check(rc == OK and data == bytes.fromhex("000009010500000003"),
          "frame_header_build basic")
    rc, data = c.frame_build_call(c.frame_header_build, [0x1000000, 1, 5, 3])
    check(rc == -101, "header build length out of range")
    rc, data = c.frame_build_call(c.frame_header_build, [9, 256, 5, 3])
    check(rc == -101, "header build type out of range")
    rc, data = c.frame_build_call(c.frame_header_build, [9, 1, 256, 3])
    check(rc == -101, "header build flags out of range")
    rc, data = c.frame_build_call(c.frame_header_build, [9, 1, 5, 1 << 31])
    check(rc == -101, "header build stream out of range")
    rc, _ = c.frame_build_call(c.frame_header_build, [9, 1, 5, 3], mode="too_small")
    check(rc == TOO_SMALL, "header build too small")
    rc, data = c.frame_build_call(c.frame_header_build, [9, 1, 5, 3], mode="exact")
    check(rc == OK and len(data) == 9, "header exact no NUL")
    check(c.frame_header_build(9, 1, 5, 3, None, 4,
                               ctypes.byref(c_sz())) == INVALID,
          "header build null out cap>0")
    check(c.frame_header_build(9, 1, 5, 3, None, 0, None) == INVALID,
          "header build null out_len")

    # Generic builder: unknown frame type and raw standard payload.
    payload = b"hello"
    p, ln, keep = c.ptr(payload)
    rc, data = c.frame_build_call(c.frame_build, [0xfa, 0x33, 0, p, ln])
    check(rc == OK and data == bytes.fromhex("000005fa3300000000") + payload,
          "generic frame build")
    parsed = c.frame_parse_one(data)
    check(parsed["status"] == 1 and parsed["frame_type"] == 0xfa and
          parsed["flags"] == 0x33 and parsed["data"] == payload and
          parsed["payload"] == payload, "generic build parse")
    c.frame_free(parsed)
    rc, _ = c.frame_build_call(c.frame_build, [0xfa, 0x33, 1 << 31, p, ln])
    check(rc == -101, "generic bad stream")
    rc, _ = c.frame_build_call(c.frame_build, [0xfa, 0x33, 0, p, 0x1000000])
    check(rc == -101, "generic huge payload len rejected")
    rc, _ = c.frame_build_call(c.frame_build, [0xfa, 0x33, 0, None, 2])
    check(rc == INVALID, "generic null payload")
    # Zero-length payload with NULL pointer.
    rc, data = c.frame_build_call(c.frame_build, [0xfa, 0, 0, None, 0])
    check(rc == OK and data == bytes.fromhex("000000fa0000000000"),
          "generic zero payload")

    # Typed builders + parse roundtrips.
    data_bytes = b"abc"
    pdata, dlen, _ = c.ptr(data_bytes)
    rc, frame = c.frame_build_call(
        c.frame_build_data, [1, True, True, 2, pdata, dlen, 16384])
    check(rc == OK, "build data")
    got = c.frame_parse_one(frame)
    check(got["status"] == 1 and got["frame_type"] == 0 and
          got["flags"] == 9 and got["stream"] == 1 and got["data"] == b"abc" and
          got["pad_len"] == 2 and got["length"] == 6, "data roundtrip")
    c.frame_free(got)

    frag = b"xy"
    pf, flen, _ = c.ptr(frag)
    rc, frame = c.frame_build_call(
        c.frame_build_headers,
        [3, False, True, True, 1, True, True, 1, 15, pf, flen, 16384])
    check(rc == OK, "build headers")
    got = c.frame_parse_one(frame)
    check(got["status"] == 1 and got["frame_type"] == 1 and
          got["flags"] == 4 | 8 | 32 and got["stream"] == 3 and
          got["has_priority"] == 1 and got["exclusive"] == 1 and
          got["dependency"] == 1 and got["weight"] == 15 and
          got["pad_len"] == 1 and got["data"] == b"xy", "headers roundtrip")
    c.frame_free(got)

    rc, frame = c.frame_build_call(c.frame_build_priority, [5, True, 2, 7])
    got = c.frame_parse_one(frame)
    check(rc == OK and got["frame_type"] == 2 and got["exclusive"] == 1 and
          got["dependency"] == 2 and got["weight"] == 7, "priority roundtrip")
    c.frame_free(got)

    rc, frame = c.frame_build_call(c.frame_build_rst_stream, [5, 8])
    got = c.frame_parse_one(frame)
    check(rc == OK and got["frame_type"] == 3 and got["code"] == 8 and
          got["length"] == 4, "rst roundtrip")
    c.frame_free(got)

    params = bytes.fromhex("00040000ffff000500004000000300000064")
    pp, pl, _ = c.ptr(params)
    rc, frame = c.frame_build_call(
        c.frame_build_settings, [False, pp, pl, 16384, 1])
    got = c.frame_parse_one(frame)
    check(rc == OK and got["frame_type"] == 4 and got["setting_count"] == 3,
          "settings roundtrip")
    check(got["payload"] == params, "settings payload copy")
    check(c.frame_setting_id(got["_handle"], 0) == 4 and
          c.frame_setting_value(got["_handle"], 0) == 65535 and
          c.frame_setting_id(got["_handle"], 2) == 3 and
          c.frame_setting_value(got["_handle"], 2) == 100,
          "settings accessors")
    c.frame_free(got)
    rc, frame = c.frame_build_call(
        c.frame_build_settings, [True, None, 0, 16384, 1])
    got = c.frame_parse_one(frame)
    check(rc == OK and got["frame_type"] == 4 and got["flags"] == 1 and
          got["setting_count"] == 0 and got["payload"] == b"", "settings ack")
    c.frame_free(got)
    rc, _ = c.frame_build_call(
        c.frame_build_settings, [True, pp, 6, 16384, 1])
    check(rc == -106, "settings ack payload frame size error")
    rc, _ = c.frame_build_call(
        c.frame_build_settings, [False, pp, 5, 16384, 1])
    check(rc == -106, "settings bad length multiple")
    bad_push = bytes.fromhex("000200000001")
    bp, bl, _ = c.ptr(bad_push)
    # role is the receiver role: receiver server (1) accepts client ENABLE_PUSH=1;
    # receiver client (0) rejects a server sending ENABLE_PUSH=1.
    rc, _ = c.frame_build_call(
        c.frame_build_settings, [False, bp, bl, 16384, 1])
    check(rc == OK, "settings enable_push=1 allowed from client sender")
    rc, _ = c.frame_build_call(
        c.frame_build_settings, [False, bp, bl, 16384, 0])
    check(rc == -101, "settings enable_push=1 rejected from server sender")
    rc, _ = c.frame_build_call(
        c.frame_build_settings, [False, bp, bl, 16384, 7])
    check(rc == INVALID, "settings invalid role")

    rc, frame = c.frame_build_call(
        c.frame_build_push_promise, [1, True, False, 0, 2, pf, flen, 16384])
    got = c.frame_parse_one(frame)
    check(rc == OK and got["frame_type"] == 5 and got["promised"] == 2 and
          got["data"] == b"xy", "push promise roundtrip")
    c.frame_free(got)

    rc, frame = c.frame_build_call(
        c.frame_build_ping, [True, 0x1122334455667788])
    got = c.frame_parse_one(frame)
    check(rc == OK and got["frame_type"] == 6 and got["flags"] == 1 and
          got["opaque"] == 0x1122334455667788 and got["length"] == 8,
          "ping roundtrip")
    c.frame_free(got)

    dbg = b"bye"
    pd, dl, _ = c.ptr(dbg)
    rc, frame = c.frame_build_call(c.frame_build_goaway, [5, 11, pd, dl, 16384])
    got = c.frame_parse_one(frame)
    check(rc == OK and got["frame_type"] == 7 and got["last_stream"] == 5 and
          got["code"] == 11 and got["data"] == b"bye", "goaway roundtrip")
    c.frame_free(got)

    rc, frame = c.frame_build_call(c.frame_build_window_update, [5, 7])
    got = c.frame_parse_one(frame)
    check(rc == OK and got["frame_type"] == 8 and got["code"] == 7 and
          got["stream"] == 5, "window update roundtrip")
    c.frame_free(got)

    rc, frame = c.frame_build_call(
        c.frame_build_continuation, [5, True, pf, flen, 16384])
    got = c.frame_parse_one(frame)
    check(rc == OK and got["frame_type"] == 9 and got["flags"] == 4 and
          got["data"] == b"xy", "continuation roundtrip")
    c.frame_free(got)

    rc, frame = c.frame_build_call(
        c.frame_build_unknown, [250, 51, 0, pd, dl, 16384])
    got = c.frame_parse_one(frame)
    check(rc == OK and got["frame_type"] == 250 and got["flags"] == 51 and
          got["data"] == b"bye", "unknown roundtrip")
    c.frame_free(got)

    # Builder validation errors.
    p1, l1, _ = c.ptr(b"a")
    checks = [
        (c.frame_build_data, [0, False, False, 0, p1, l1, 16384], -101),
        (c.frame_build_data, [1, False, True, 256, p1, l1, 16384], -101),
        (c.frame_build_data, [1, False, False, 0, p1, l1, 16384, ], -3),
    ]
    rc, _ = c.frame_build_call(c.frame_build_data,
                               [0, False, False, 0, p1, l1, 16384])
    check(rc == -101, "data stream 0")
    rc, _ = c.frame_build_call(c.frame_build_data,
                               [1, False, True, 256, p1, l1, 16384])
    check(rc == -101, "data pad_len > 255")
    big = bytes(16385)
    pb, lbl, _ = c.ptr(big)
    rc, _ = c.frame_build_call(c.frame_build_data,
                               [1, False, False, 0, pb, lbl, 16384])
    check(rc == -106, "data exceeds max frame size")
    rc, _ = c.frame_build_call(c.frame_build_headers,
                               [1, False, True, False, 0, True, False, 1, 0,
                                pf, flen, 16384])
    check(rc == -101, "headers self dependency")
    rc, _ = c.frame_build_call(c.frame_build_headers,
                               [1, False, True, False, 0, False, False, 0, 256,
                                pf, flen, 16384])
    check(rc == -101, "headers weight > 255")
    rc, _ = c.frame_build_call(c.frame_build_priority, [0, False, 0, 0])
    check(rc == -101, "priority stream 0")
    rc, _ = c.frame_build_call(c.frame_build_rst_stream, [0, 0])
    check(rc == -101, "rst stream 0")
    rc, _ = c.frame_build_call(c.frame_build_rst_stream, [1, 1 << 32])
    check(rc == -101, "rst code out of range")
    rc, _ = c.frame_build_call(c.frame_build_ping, [False, 0])
    check(rc == OK, "ping ok")
    rc, _ = c.frame_build_call(c.frame_build_push_promise,
                               [1, True, False, 0, 0, pf, flen, 16384])
    check(rc == -101, "push promised 0")
    rc, _ = c.frame_build_call(c.frame_build_push_promise,
                               [0, True, False, 0, 2, pf, flen, 16384])
    check(rc == -101, "push stream 0")
    rc, _ = c.frame_build_call(c.frame_build_goaway,
                               [1 << 31, 0, None, 0, 16384])
    check(rc == -101, "goaway last stream out of range")
    rc, _ = c.frame_build_call(c.frame_build_goaway, [0, 0, pb, lbl, 16384])
    check(rc == -106, "goaway debug too long")
    rc, _ = c.frame_build_call(c.frame_build_window_update, [0, 0])
    check(rc == -101, "window increment 0")
    rc, _ = c.frame_build_call(c.frame_build_window_update, [0, 1 << 31])
    check(rc == -101, "window increment too large")
    rc, _ = c.frame_build_call(c.frame_build_continuation,
                               [0, True, pf, flen, 16384])
    check(rc == -101, "continuation stream 0")
    rc, _ = c.frame_build_call(c.frame_build_unknown,
                               [8, 0, 0, pd, dl, 16384])
    check(rc == -101, "unknown type < 9")
    # Null/out_len validation across builders.
    check(c.frame_build_ping(False, 0, None, 4, ctypes.byref(c_sz())) == INVALID,
          "ping null out cap>0")
    check(c.frame_build_window_update(0, 1, None, 0, None) == INVALID,
          "window update null out_len")
    check(c.frame_build_data(1, False, False, 0, None, 3, 16384, None, 0,
                             ctypes.byref(c_sz())) == INVALID,
          "data null payload ptr")
    # Mutable input copies: result owns payload after caller buffer changes.
    raw = bytes.fromhex("000003000000000001") + b"abc"
    buf = ctypes.create_string_buffer(raw, len(raw))
    r = c.frame_parse(ctypes.cast(buf, u8p), len(raw), 16384, 1)
    for i in range(len(raw)):
        buf[i] = b"Z"
    check(c.frame_status(r) == 1, "mutable parse status")
    n = c_sz(0)
    ob = ctypes.create_string_buffer(8)
    rc = c.lib.anhttp2_frame_data(r, ctypes.cast(ob, u8p), 8, ctypes.byref(n))
    check(rc == OK and n.value == 3 and ob.raw[:3] == b"abc",
          "parse result owns input copy")
    c.frame_result_free(r)


def cli_conn(role, maxf, maxhl, maxc, nopen, chunks):
    line = f"{role} {maxf} {maxhl} {maxc} {nopen} {len(chunks)} " + " ".join(
        hx(c) for c in chunks)
    out = run_cli(["conn"], [line])
    recs = []
    feed_err = None
    begun = 0
    started = False
    for l in out:
        if l == "BEGIN":
            started = True
            continue
        assert started, out
        if l.startswith("O ") and begun < nopen:
            recs.append({"kind": "begin", "stream": int(l.split()[1])})
            begun += 1
            continue
        if l == "OK":
            break
        if l.startswith("ERR "):
            feed_err = int(l.split()[1])
            break
        p = l.split()
        if p[0] == "D":
            recs.append({"type": 1, "stream": int(p[1]), "flags": int(p[2]),
                         "data": bytes.fromhex(p[3]) if p[3] != "-" else b""})
        elif p[0] == "H":
            stream = int(p[1]); flags = int(p[2]); hc = int(p[3])
            hdrs = []
            for tok in p[4:4 + hc]:
                n, v = tok.split(":", 1)
                hdrs.append((bytes.fromhex(n) if n != "-" else b"",
                             bytes.fromhex(v) if v != "-" else b""))
            recs.append({"type": 2, "stream": stream, "flags": flags,
                         "headers": hdrs})
        elif p[0] == "P":
            stream = int(p[1]); flags = int(p[2]); promised = int(p[3])
            hc = int(p[4])
            hdrs = []
            for tok in p[5:5 + hc]:
                n, v = tok.split(":", 1)
                hdrs.append((bytes.fromhex(n) if n != "-" else b"",
                             bytes.fromhex(v) if v != "-" else b""))
            recs.append({"type": 6, "stream": stream, "flags": flags,
                         "aux1": promised, "headers": hdrs})
        elif p[0] == "Y":
            recs.append({"type": 3, "stream": int(p[1]), "flags": int(p[2]),
                         "aux1": int(p[3]), "aux2": int(p[4]),
                         "aux3": int(p[5])})
        elif p[0] == "R":
            recs.append({"type": 4, "stream": int(p[1]), "aux1": int(p[2])})
        elif p[0] == "S":
            flags = int(p[1]); count = int(p[2])
            settings = []
            for tok in p[3:3 + count]:
                i, v = tok.split("=", 1)
                settings.append((int(i), int(v)))
            recs.append({"type": 5, "flags": flags, "aux1": count,
                         "settings": settings})
        elif p[0] == "G":
            recs.append({"type": 7, "flags": int(p[1]), "opaque": int(p[2])})
        elif p[0] == "O":
            recs.append({"type": 8, "aux1": int(p[1]), "aux2": int(p[2]),
                         "data": bytes.fromhex(p[3]) if p[3] != "-" else b""})
        elif p[0] == "W":
            recs.append({"type": 9, "stream": int(p[1]), "aux1": int(p[2])})
        elif p[0] == "U":
            recs.append({"type": 10, "aux1": int(p[1]), "stream": int(p[2]),
                         "flags": int(p[3]),
                         "data": bytes.fromhex(p[4]) if p[4] != "-" else b""})
        elif p[0] == "E":
            recs.append({"type": 11, "stream": int(p[1]), "aux1": int(p[2])})
        else:
            raise AssertionError(f"unknown conn CLI line: {l}")
    return recs, feed_err


def conn_match(cli_events, c_events):
    cli_evs = [e for e in cli_events if e.get("kind") != "begin"]
    check(len(cli_evs) == len(c_events),
          f"conn event count {len(cli_evs)} != {len(c_events)}")
    for i, (ce, ge) in enumerate(zip(cli_evs, c_events)):
        for k, v in ce.items():
            if k == "type":
                check(ge["type"] == v, f"event {i} type {ge['type']} != {v}")
            elif k == "settings":
                check(ge.get("settings") == v, f"event {i} settings")
            elif k == "opaque":
                check(ge.get("opaque") == v, f"event {i} opaque")
            elif k in ("data", "headers"):
                check(ge.get(k) == v, f"event {i} {k}: {ge.get(k)} != {v}")
            else:
                check(ge.get(k) == v,
                      f"event {i} {k}: {ge.get(k)} != {v}")


def conn_scenario(chunks, role=1, maxf=16384, maxhl=65536, maxc=100,
                  nopen=0, split_feeds=None):
    return {"chunks": chunks, "role": role, "maxf": maxf, "maxhl": maxhl,
            "maxc": maxc, "nopen": nopen, "feeds": split_feeds}


def test_conn(c):
    pref = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
    def build(fn, *args):
        n = c_sz(0)
        rc = fn(*args, None, 0, ctypes.byref(n))
        check(rc in (TOO_SMALL, OK), f"conn build size rc={rc}")
        need = n.value
        buf = ctypes.create_string_buffer(need + 1)
        rc = fn(*args, ctypes.cast(buf, u8p), need + 1, ctypes.byref(n))
        check(rc == OK, f"conn build rc={rc}")
        return buf.raw[:n.value]

    def hdr_frame(stream, end_stream, fragment, end_headers=True,
                  priority=False, padded=False, pad=0):
        p, ln, _ = c.ptr(fragment)
        return build(c.frame_build_headers, stream, end_stream, end_headers,
                     padded, pad, priority, False, 0, 0, p, ln, 16384)

    settings_empty = build(c.frame_build_settings, False, None, 0, 16384, 1)
    hblock = bytes.fromhex("828684418cf1e3c2e5f23a6ba0ab90f4ff")
    headers = hdr_frame(1, False, hblock)
    d1 = build(c.frame_build_data, 1, False, False, 0,
               *c.ptr(b"hello")[:2], 16384)
    d2 = build(c.frame_build_data, 1, True, False, 0,
               *c.ptr(b" world")[:2], 16384)

    # 1. Basic server connection all in one feed (matches CLI conn mode).
    stream = pref + settings_empty + headers + d1 + d2
    chunks = [stream]
    cli_ev, cli_err = cli_conn(1, 16384, 65536, 100, 0, chunks)
    h = c.conn_new(1, 16384, 65536, 100, 65535)
    check(h > 0, "conn new")
    st, cons, ec, sid = c.conn_feed_call(h, stream)
    check(st == 0 and cons == len(stream) and ec == 0 and sid == 0,
          "basic feed result")
    evs = c.conn_events(h)
    conn_match(cli_ev, evs)
    check([e["type"] for e in evs] == [5, 2, 1, 1], "basic event types")
    check(evs[1]["headers"] == [
        (b":method", b"GET"), (b":scheme", b"http"), (b":path", b"/"),
        (b":authority", b"www.example.com")], "basic headers")
    check(evs[2]["data"] == b"hello" and evs[3]["data"] == b" world" and
          evs[3]["flags"] == 1, "basic data")
    check(c.conn_stream_state(h, 1) == 5, "half closed remote")
    check(c.conn_event_type(h, 99) == -1 and
          c.conn_event_stream(h, 99) == 0 and
          c.conn_event_header_count(h, 99) == 0 and
          c.conn_event_data(h, 99, None, 0, ctypes.byref(c_sz())) == INVALID,
          "invalid event accessors")
    # header buffer semantics on the live event
    n = c_sz(0)
    rc = c.conn_event_header_name(h, 1, 0, None, 0, ctypes.byref(n))
    check(rc == TOO_SMALL and n.value == 7, "conn header size query")
    buf = ctypes.create_string_buffer(8)
    rc = c.conn_event_header_name(h, 1, 0, ctypes.cast(buf, u8p), 7,
                                  ctypes.byref(n))
    check(rc == OK and n.value == 7 and buf.raw[:7] == b":method" and
          buf.raw[7] == 0, "conn header exact cap no NUL")
    buf2 = ctypes.create_string_buffer(8)
    rc = c.conn_event_header_value(h, 1, 9, ctypes.cast(buf2, u8p), 8,
                                   ctypes.byref(n))
    check(rc == NO_HEADER and n.value == 0, "conn header idx range")
    rc = c.conn_event_header_name(h, 1, 0, None, 4, ctypes.byref(n))
    check(rc == INVALID, "conn header null out cap>0")
    rc = c.conn_event_header_name(h, 1, 0, ctypes.cast(buf, u8p), 8, None)
    check(rc == INVALID, "conn header null out_len")
    c.conn_free(h)

    # 2. Split feeds byte-by-byte and odd chunk boundaries, cross-checked.
    for step in (1, 3, 7, 29):
        pieces = [stream[i:i + step] for i in range(0, len(stream), step)]
        cli_ev, cli_err = cli_conn(1, 16384, 65536, 100, 0, pieces)
        h = c.conn_new(1, 16384, 65536, 100, 65535)
        all_evs = []
        for piece in pieces:
            st, _, _, _ = c.conn_feed_call(h, piece)
            check(st == 0, f"split feed step={step} status {st}")
            all_evs.extend(c.conn_events(h))
        conn_match(cli_ev, all_evs)
        # Concatenate event data/headers.
        data = b"".join(e["data"] for e in all_evs if e["type"] == 1)
        check(data == b"hello world", f"split data step={step}")
        hdr_ev = [e for e in all_evs if e["type"] == 2][0]
        check(hdr_ev["stream"] == 1 and len(hdr_ev["headers"]) == 4,
              "split headers")
        c.conn_free(h)

    # 3. Rich event stream: settings, priority, window updates, data, ping,
    # goaway, unknown, rst_stream, and stream states.
    params = (struct.pack(">HI", 3, 100) + struct.pack(">HI", 4, 65535) +
              struct.pack(">HI", 1, 4096))
    pp, ppl, _ = c.ptr(params)
    settings = build(c.frame_build_settings, False, pp, ppl, 16384, 1)
    prio = build(c.frame_build_priority, 1, True, 0, 5)
    wu0 = build(c.frame_build_window_update, 0, 100)
    wu1 = build(c.frame_build_window_update, 1, 50)
    ping = build(c.frame_build_ping, False, 0x0102030405060708)
    goaway = build(c.frame_build_goaway, 1, 0, *c.ptr(b"bye")[:2], 16384)
    unknown = build(c.frame_build_unknown, 250, 0x33, 7, *c.ptr(b"ext")[:2],
                    16384)
    rst = build(c.frame_build_rst_stream, 1, 8)
    rich = (pref + settings + headers + prio + wu0 + wu1 + d1 + ping +
            goaway + unknown + rst)
    cli_ev, cli_err = cli_conn(1, 16384, 65536, 100, 0, [rich])
    h = c.conn_new(1, 16384, 65536, 100, 65535)
    st, cons, ec, sid = c.conn_feed_call(h, rich)
    check(st == 0 and ec == 0, f"rich feed status={st} ec={ec}")
    evs = c.conn_events(h)
    conn_match(cli_ev, evs)
    types = [e["type"] for e in evs]
    check(types == [5, 2, 3, 9, 9, 1, 7, 8, 10, 4], f"rich types {types}")
    check(evs[0]["settings"] == [(3, 100), (4, 65535), (1, 4096)],
          "settings event values")
    check(evs[2]["aux1"] == 1 and evs[2]["aux2"] == 0 and
          evs[2]["aux3"] == 5, "priority fields")
    check(evs[3]["stream"] == 0 and evs[3]["aux1"] == 100 and
          evs[4]["stream"] == 1 and evs[4]["aux1"] == 50, "window updates")
    check(evs[6]["opaque"] == 0x0102030405060708, "ping opaque")
    check(evs[7]["aux1"] == 1 and evs[7]["aux2"] == 0 and
          evs[7]["data"] == b"bye", "goaway event")
    check(evs[8]["aux1"] == 250 and evs[8]["stream"] == 7 and
          evs[8]["flags"] == 0x33 and evs[8]["data"] == b"ext", "unknown event")
    check(evs[9]["stream"] == 1 and evs[9]["aux1"] == 8, "rst event")
    check(c.conn_stream_state(h, 1) == -1, "rst removes stream")
    check(c.conn_stream_state(h, 99) == -1, "unknown stream state")
    check(c.conn_peer_window(h, 0) == 65535 + 100, "peer window connection")
    c.conn_free(h)

    # 4. Client role: local stream begin, response headers, push promise,
    # flow-control window, and settings event.
    h = c.conn_new(0, 16384, 65536, 100, 65535)
    check(h > 0, "client conn new")
    check(c.conn_begin_stream(h) == 1, "client begin stream 1")
    check(c.conn_begin_stream(h) == 3, "client begin stream 3")
    srv_settings = build(c.frame_build_settings, False, None, 0, 16384, 0)
    resp_block = bytes.fromhex("88")  # :status 200
    resp_hdr = hdr_frame(1, True, resp_block)
    push_hdr = build(c.frame_build_push_promise, 1, True, False, 0, 2,
                     *c.ptr(hblock)[:2], 16384)
    srv_chunks = [srv_settings + resp_hdr + push_hdr]
    cli_ev, cli_err = cli_conn(0, 16384, 65536, 100, 2, srv_chunks)
    st, _, ec, _ = c.conn_feed_call(h, srv_chunks[0])
    check(cli_err is None and st == 0 and ec == 0,
          f"client feed st={st} ec={ec} cli_err={cli_err}")
    evs = c.conn_events(h)
    conn_match(cli_ev, evs)
    check(evs[0]["type"] == 5 and evs[1]["type"] == 2 and
          evs[1]["headers"] == [(b":status", b"200")] and
          evs[1]["flags"] == 5, "client response headers")
    check(evs[2]["type"] == 6 and evs[2]["aux1"] == 2 and
          evs[2]["headers"] == [
              (b":method", b"GET"), (b":scheme", b"http"), (b":path", b"/"),
              (b":authority", b"www.example.com")], "push promise event")
    check(c.conn_stream_state(h, 1) == 5, "client stream half closed remote")
    c.conn_free(h)

    # 5. Error paths and connection error stickiness / stream errors.
    # RST_STREAM on idle stream -> connection PROTOCOL_ERROR.
    bad = pref + settings_empty + build(c.frame_build_rst_stream, 1, 8)
    cli_ev, cli_err = cli_conn(1, 16384, 65536, 100, 0, [bad])
    check(cli_err == 1, "CLI idle rst error")
    h = c.conn_new(1, 16384, 65536, 100, 65535)
    st, cons, ec, sid = c.conn_feed_call(h, bad)
    check(st == 2 and ec == 1, "idle rst conn error")
    evs = c.conn_events(h)
    conn_match(cli_ev, evs)
    # Sticky connection error on next feed.
    st2, _, ec2, _ = c.conn_feed_call(h, b"")
    check(st2 == 2 and ec2 == 1, "sticky conn error")
    c.conn_free(h)

    # Invalid SETTINGS INITIAL_WINDOW_SIZE -> FLOW_CONTROL_ERROR.
    bad_set = bytes.fromhex("000006040000000000000480000000")
    cli_ev, cli_err = cli_conn(1, 16384, 65536, 100, 0,
                               [pref + settings_empty + bad_set])
    check(cli_err == 3, "CLI flow control error")
    h = c.conn_new(1, 16384, 65536, 100, 65535)
    st, _, ec, _ = c.conn_feed_call(h, pref + settings_empty + bad_set)
    check(st == 2 and ec == 3, "flow control conn error")
    conn_match(cli_ev, c.conn_events(h))
    c.conn_free(h)

    # Invalid uppercase header -> stream error, connection stays alive.
    bad_block = bytes.fromhex(
        "828784410b6578616d706c652e636f6d4004486f73740b6578616d706c652e636f6d")
    bad_hdr = hdr_frame(1, False, bad_block)
    seq = pref + settings_empty + bad_hdr
    cli_ev, cli_err = cli_conn(1, 16384, 65536, 100, 0, [seq])
    h = c.conn_new(1, 16384, 65536, 100, 65535)
    st, _, ec, _ = c.conn_feed_call(h, seq)
    check(st == 0 and ec == 0, "stream error keeps connection alive")
    evs = c.conn_events(h)
    conn_match(cli_ev, evs)
    check(evs[-1]["type"] == 11 and evs[-1]["stream"] == 1 and
          evs[-1]["aux1"] == 1, "stream error event")
    check(c.conn_stream_state(h, 1) == -1, "stream error closes stream")
    c.conn_free(h)

    # CONTINUATION sequencing error -> connection PROTOCOL_ERROR.
    cont_hdr = build(c.frame_build_continuation, 1, True, *c.ptr(b"x")[:2], 16384)
    seq = pref + settings_empty + cont_hdr
    cli_ev, cli_err = cli_conn(1, 16384, 65536, 100, 0, [seq])
    check(cli_err == 1, "CLI continuation error")
    h = c.conn_new(1, 16384, 65536, 100, 65535)
    st, _, ec, _ = c.conn_feed_call(h, seq)
    check(st == 2 and ec == 1, "continuation conn error")
    conn_match(cli_ev, c.conn_events(h))
    c.conn_free(h)

    # 6. Preface partial feed, invalid arguments, local helpers.
    h = c.conn_new(1, 16384, 65536, 100, 65535)
    st, cons, ec, _ = c.conn_feed_call(h, pref[:10])
    check(st == 0 and cons == 10 and ec == 0, "partial preface feed")
    check(c.conn_events(h) == [], "partial preface no events")
    st, cons, ec, _ = c.conn_feed_call(h, pref[10:])
    check(st == 0 and cons == 14, "rest preface feed")
    c.conn_free(h)
    check(c.conn_new(2, 16384, 65536, 100, 65535) == 0, "invalid role conn")
    check(c.conn_new(1, 100, 65536, 100, 65535) == 0, "invalid max frame conn")
    check(c.conn_new(1, 16384, 65536, 100, 1 << 31) == 0,
          "invalid window conn")
    h = c.conn_new(1, 16384, 65536, 0, 65535)
    check(h > 0 and c.conn_begin_stream(h) == 2,
          "server local stream id 2 even with peer limit 0")
    st, _, ec, _ = c.conn_feed_call(h, pref + settings_empty + headers)
    check(st == 0 and ec == 0, "refused stream feed ok")
    evs = c.conn_events(h)
    check(evs[-1]["type"] == 11 and evs[-1]["aux1"] == 7,
          "peer stream refused at max concurrent 0")
    c.conn_free(h)
    check(c.conn_feed(0, None, 0, None, None, None) == INVALID,
          "invalid conn feed")
    h = c.conn_new(1, 16384, 65536, 100, 65535)
    check(c.conn_feed(h, None, 4, None, None, None) == INVALID,
          "conn feed null data")
    check(c.conn_set_local_settings(h, 16384, 1000, 50, 65535) == OK,
          "set local settings")
    check(c.conn_set_local_settings(h, 100, 1000, 50, 65535) == INVALID,
          "set local settings invalid")
    check(c.conn_window_update_local(h, 0, 100) == OK,
          "window update local conn")
    check(c.conn_window_update_local(h, 0, 0) == INVALID,
          "window update local zero")
    check(c.conn_window_update_local(h, 1, 100) == INVALID,
          "window update local unknown stream")
    check(c.conn_window_update_local(h, 0, 1 << 31) == INVALID,
          "window update local too large")
    check(c.conn_peer_window(0, 0) == 0 and c.conn_stream_state(0, 0) == -1 and
          c.conn_begin_stream(0) == 0, "invalid conn helpers")
    check(c.conn_event_count(0) == 0 and c.conn_event_type(0, 0) == -1,
          "invalid conn event accessors")
    c.conn_free(h)
    c.conn_free(0)
    c.conn_free(-4)

    # 7. Preface copy buffer semantics.
    n = c_sz(0)
    rc = c.conn_preface(None, 0, ctypes.byref(n))
    check(rc == TOO_SMALL and n.value == 24, "preface size query")
    pf = ctypes.create_string_buffer(25)
    rc = c.conn_preface(ctypes.cast(pf, u8p), 25, ctypes.byref(n))
    check(rc == OK and n.value == 24 and pf.raw[:24] == pref and
          pf.raw[24] == 0, "preface copy")
    rc = c.conn_preface(None, 3, ctypes.byref(n))
    check(rc == INVALID, "preface null out cap>0")
    rc = c.conn_preface(ctypes.cast(pf, u8p), 25, None)
    check(rc == INVALID, "preface null out_len")

    # 8. Max header list size limits decode and yields stream error.
    h = c.conn_new(1, 16384, 10, 100, 65535)
    seq = pref + settings_empty + headers
    st, _, ec, _ = c.conn_feed_call(h, seq)
    check(st == 0 and ec == 0, "list limit feed ok")
    evs = c.conn_events(h)
    check(evs and evs[-1]["type"] == 11 and evs[-1]["aux1"] == 1,
          "list size stream protocol error")
    c.conn_free(h)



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
    test_frames_parse(c)
    test_frames_build(c)
    test_conn(c)
    check(c.copy_string(c.error_name, 0) == b"NO_ERROR", "error_name 0")
    check(c.copy_string(c.error_name, 6) == b"FRAME_SIZE_ERROR", "error_name 6")
    check(c.copy_string(c.error_name, -1) == b"invalid argument", "error_name -1")
    check(c.copy_string(c.error_name, -106) == b"FRAME_SIZE_ERROR", "error_name -106")
    print(f"capi_smoke: {CASES} checks PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
