#!/usr/bin/env python3
"""Bidirectional connection-driver smoke/compliance test for the anhttp2 C ABI.

Exercises the send-side C ABI (HEADERS/CONTINUATION, DATA flow control and
queueing, SETTINGS/PING/WINDOW_UPDATE/RST_STREAM/GOAWAY, automatic and explicit
ACK policies, partial output polling, HPACK table sync, errors and invalid
handles) with in-memory client <-> server connections. This is a driver test,
not an HttpArena end-to-end benchmark.
"""
import ctypes
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.environ.get("ANHTTP2_LIB", os.path.join(ROOT, "build", "libanhttp2.so"))

OK = 0
INVALID = -1
NO_MEMORY = -2
TOO_SMALL = -3

u8p = ctypes.c_void_p
szp = ctypes.POINTER(ctypes.c_size_t)
i64 = ctypes.c_int64
u64 = ctypes.c_uint64
c_sz = ctypes.c_size_t
c_bool = ctypes.c_bool
CASES = 0


def check(cond, what):
    global CASES
    CASES += 1
    if not cond:
        raise AssertionError(what)


class Header(ctypes.Structure):
    _fields_ = [
        ("name", u8p), ("name_len", c_sz),
        ("value", u8p), ("value_len", c_sz),
        ("flags", ctypes.c_uint32), ("reserved", ctypes.c_uint32),
    ]


class Setting(ctypes.Structure):
    _fields_ = [
        ("id", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32),
        ("value", u64),
    ]


class DriverCapi:
    def __init__(self, path):
        L = ctypes.CDLL(path)

        def bind(name, restype, argtypes):
            fn = getattr(L, name)
            fn.restype = restype
            fn.argtypes = argtypes
            return fn

        self.conn_new = bind("anhttp2_conn_new", i64, [u64] * 5)
        self.conn_free = bind("anhttp2_conn_free", None, [i64])
        self.conn_set_local_settings = bind(
            "anhttp2_conn_set_local_settings", i64, [i64] + [u64] * 4)
        self.conn_set_local_settings_ex = bind(
            "anhttp2_conn_set_local_settings_ex", i64, [i64] + [u64] * 6)
        self.conn_set_auto = bind("anhttp2_conn_set_auto", i64, [i64, u64])
        self.conn_get_auto = bind("anhttp2_conn_get_auto", u64, [i64])
        self.conn_local_setting = bind("anhttp2_conn_local_setting", u64, [i64, u64])
        self.conn_peer_setting = bind("anhttp2_conn_peer_setting", u64, [i64, u64])
        self.conn_state_flags = bind("anhttp2_conn_state_flags", u64, [i64])
        self.conn_error_code = bind("anhttp2_conn_error_code", i64, [i64])
        self.conn_last_error = bind("anhttp2_conn_last_error", i64, [i64])
        self.conn_settings_frames_sent = bind(
            "anhttp2_conn_settings_frames_sent", u64, [i64])
        self.conn_settings_frames_acked = bind(
            "anhttp2_conn_settings_frames_acked", u64, [i64])
        self.conn_local_window = bind("anhttp2_conn_local_window", i64, [i64, u64])
        self.conn_queue_preface = bind("anhttp2_conn_queue_preface", i64, [i64])
        self.conn_start = bind("anhttp2_conn_start", i64, [i64])
        self.conn_preface = bind("anhttp2_conn_preface", i64, [u8p, c_sz, szp])
        self.conn_feed = bind(
            "anhttp2_conn_feed", i64, [i64, u8p, c_sz, szp, szp, szp])
        self.conn_poll = bind(
            "anhttp2_conn_poll", i64, [i64, u8p, c_sz, szp])
        self.conn_outgoing_len = bind("anhttp2_conn_outgoing_len", u64, [i64])
        self.conn_submit_settings = bind(
            "anhttp2_conn_submit_settings", i64,
            [i64, ctypes.POINTER(Setting), c_sz])
        self.conn_submit_local_settings = bind(
            "anhttp2_conn_submit_local_settings", i64, [i64])
        self.conn_submit_settings_ack = bind(
            "anhttp2_conn_submit_settings_ack", i64, [i64])
        self.conn_submit_ping = bind(
            "anhttp2_conn_submit_ping", i64, [i64, u64, c_bool])
        self.conn_submit_goaway = bind(
            "anhttp2_conn_submit_goaway", i64, [i64, u64, u64, u8p, c_sz])
        self.conn_submit_rst_stream = bind(
            "anhttp2_conn_submit_rst_stream", i64, [i64, u64, u64])
        self.conn_submit_window_update = bind(
            "anhttp2_conn_submit_window_update", i64, [i64, u64, u64])
        self.conn_submit_priority = bind(
            "anhttp2_conn_submit_priority", i64, [i64, u64, c_bool, u64, u64])
        self.conn_submit_headers = bind(
            "anhttp2_conn_submit_headers", i64,
            [i64, u64, ctypes.POINTER(Header), c_sz, c_bool])
        self.conn_submit_request = bind(
            "anhttp2_conn_submit_request", i64,
            [i64, ctypes.POINTER(Header), c_sz, c_bool, szp])
        self.conn_submit_response = bind(
            "anhttp2_conn_submit_response", i64,
            [i64, u64, ctypes.POINTER(Header), c_sz, c_bool])
        self.conn_submit_data = bind(
            "anhttp2_conn_submit_data", i64, [i64, u64, u8p, c_sz, c_bool])
        self.conn_stream_state = bind(
            "anhttp2_conn_stream_state", i64, [i64, u64])
        self.conn_peer_window = bind("anhttp2_conn_peer_window", i64, [i64, u64])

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

        # standalone frame/HPACK tools for byte-level cross-checks
        self.frame_parse = bind(
            "anhttp2_frame_parse", i64, [u8p, c_sz, u64, u64])
        self.frame_result_free = bind("anhttp2_frame_result_free", None, [i64])
        self.frame_status = bind("anhttp2_frame_status", i64, [i64])
        self.frame_type = bind("anhttp2_frame_type", u64, [i64])
        self.frame_flags = bind("anhttp2_frame_flags", u64, [i64])
        self.frame_stream_id = bind("anhttp2_frame_stream_id", u64, [i64])
        self.frame_data = bind("anhttp2_frame_data", i64, [i64, u8p, c_sz, szp])
        self.frame_data_len = bind("anhttp2_frame_data_len", u64, [i64])
        self.frame_length = bind("anhttp2_frame_length", u64, [i64])
        self.frame_consumed = bind("anhttp2_frame_consumed", u64, [i64])
        self.hpack_dec_new = bind("anhttp2_hpack_decoder_new", i64, [u64])
        self.hpack_dec_free = bind("anhttp2_hpack_decoder_free", None, [i64])
        self.hpack_decode_block = bind(
            "anhttp2_hpack_decode_block", i64, [i64, u8p, c_sz])
        self.hpack_result_free = bind("anhttp2_hpack_result_free", None, [i64])
        self.hpack_result_status = bind(
            "anhttp2_hpack_result_status", i64, [i64])
        self.hpack_result_count = bind(
            "anhttp2_hpack_result_header_count", u64, [i64])
        self.hpack_result_name = bind(
            "anhttp2_hpack_result_header_name", i64, [i64, c_sz, u8p, c_sz, szp])
        self.hpack_result_value = bind(
            "anhttp2_hpack_result_header_value", i64, [i64, c_sz, u8p, c_sz, szp])

    def headers(self, items):
        arr = (Header * len(items))()
        refs = []
        for i, item in enumerate(items):
            name, value = item[0], item[1]
            flags = item[2] if len(item) > 2 else 0
            nb = name if isinstance(name, bytes) else name.encode()
            vb = value if isinstance(value, bytes) else value.encode()
            nbuf = ctypes.create_string_buffer(nb)
            vbuf = ctypes.create_string_buffer(vb)
            refs.append((nbuf, vbuf))
            arr[i].name = ctypes.cast(nbuf, u8p)
            arr[i].name_len = len(nb)
            arr[i].value = ctypes.cast(vbuf, u8p)
            arr[i].value_len = len(vb)
            arr[i].flags = flags
        return arr, refs

    def submit_data(self, conn, stream, data, end_stream):
        buf = ctypes.create_string_buffer(data) if data else None
        ptr = ctypes.cast(buf, u8p) if buf is not None else None
        return self.conn_submit_data(conn, stream, ptr, len(data), end_stream)

    def poll_all(self, conn, cap=None):
        out = bytearray()
        while True:
            pending = self.conn_outgoing_len(conn)
            if pending == 0:
                return bytes(out)
            size = cap if cap is not None else pending
            if size == 0:
                size = 1
            buf = ctypes.create_string_buffer(size)
            n = c_sz(0)
            rc = self.conn_poll(conn, ctypes.cast(buf, u8p), size,
                                ctypes.byref(n))
            check(rc == OK and 0 < n.value <= size,
                  f"poll_all rc={rc} n={n.value} size={size}")
            out += buf.raw[:n.value]

    def feed_events(self, conn, data):
        buf = ctypes.create_string_buffer(data) if data else None
        ptr = ctypes.cast(buf, u8p) if buf is not None else None
        consumed = c_sz(0)
        errcode = c_sz(0)
        streamid = c_sz(0)
        rc = self.conn_feed(conn, ptr, len(data), ctypes.byref(consumed),
                            ctypes.byref(errcode), ctypes.byref(streamid))
        evs = []
        for i in range(self.conn_event_count(conn)):
            etype = self.conn_event_type(conn, i)
            ev = {
                "type": etype,
                "stream": self.conn_event_stream(conn, i),
                "flags": self.conn_event_flags(conn, i),
                "aux1": self.conn_event_aux1(conn, i),
                "aux2": self.conn_event_aux2(conn, i),
                "len": self.conn_event_len(conn, i),
            }
            if etype == 1:
                n = c_sz(0)
                self.conn_event_data(conn, i, None, 0, ctypes.byref(n))
                b = ctypes.create_string_buffer(n.value) if n.value else None
                if n.value:
                    self.conn_event_data(conn, i, ctypes.cast(b, u8p),
                                         n.value, ctypes.byref(n))
                ev["data"] = b.raw[:n.value] if b is not None else b""
            elif etype == 2:
                hc = self.conn_event_header_count(conn, i)
                hs = []
                for j in range(hc):
                    nn = c_sz(0)
                    self.conn_event_header_name(conn, i, j, None, 0,
                                                ctypes.byref(nn))
                    nb = (ctypes.create_string_buffer(nn.value)
                          if nn.value else None)
                    if nn.value:
                        self.conn_event_header_name(
                            conn, i, j, ctypes.cast(nb, u8p), nn.value,
                            ctypes.byref(nn))
                    vn = c_sz(0)
                    self.conn_event_header_value(conn, i, j, None, 0,
                                                 ctypes.byref(vn))
                    vb = (ctypes.create_string_buffer(vn.value)
                          if vn.value else None)
                    if vn.value:
                        self.conn_event_header_value(
                            conn, i, j, ctypes.cast(vb, u8p), vn.value,
                            ctypes.byref(vn))
                    hs.append((nb.raw[:nn.value] if nb is not None else b"",
                               vb.raw[:vn.value] if vb is not None else b""))
                ev["headers"] = hs
            elif etype == 5:
                cnt = self.conn_event_setting_count(conn, i)
                ev["settings"] = [
                    (self.conn_event_setting_id(conn, i, j),
                     self.conn_event_setting_value(conn, i, j))
                    for j in range(cnt)]
            elif etype == 7:
                ev["opaque"] = self.conn_event_ping_opaque(conn, i)
            elif etype in (8, 10, 13, 14, 15):
                n = c_sz(0)
                self.conn_event_data(conn, i, None, 0, ctypes.byref(n))
                b = ctypes.create_string_buffer(n.value) if n.value else None
                if n.value:
                    self.conn_event_data(conn, i, ctypes.cast(b, u8p),
                                         n.value, ctypes.byref(n))
                blob = b.raw[:n.value] if b is not None else b""
                if etype == 8:
                    ev["debug"] = blob
                else:
                    ev["data"] = blob
            evs.append(ev)
        return rc, consumed.value, errcode.value, streamid.value, evs

    def parse_frames(self, data):
        frames = []
        pos = 0
        while pos < len(data):
            check(pos + 9 <= len(data), "frame header available")
            length = int.from_bytes(data[pos:pos + 3], "big")
            ftype = data[pos + 3]
            flags = data[pos + 4]
            stream = int.from_bytes(data[pos + 5:pos + 9], "big") & 0x7fffffff
            check(pos + 9 + length <= len(data), "frame payload complete")
            payload = data[pos + 9:pos + 9 + length]
            frames.append((ftype, flags, stream, payload))
            pos += 9 + length
        check(pos == len(data), "frame bytes consumed exactly")
        return frames

    def decode_hpack(self, dec, block):
        buf = ctypes.create_string_buffer(block) if block else None
        r = self.hpack_decode_block(
            dec, ctypes.cast(buf, u8p) if buf is not None else None,
            len(block))
        check(r > 0, "hpack result handle")
        status = self.hpack_result_status(r)
        count = self.hpack_result_count(r)
        hs = []
        if status == 0:
            for i in range(count):
                nn = c_sz(0)
                self.hpack_result_name(r, i, None, 0, ctypes.byref(nn))
                nb = ctypes.create_string_buffer(nn.value) if nn.value else None
                if nn.value:
                    self.hpack_result_name(r, i, ctypes.cast(nb, u8p),
                                           nn.value, ctypes.byref(nn))
                vn = c_sz(0)
                self.hpack_result_value(r, i, None, 0, ctypes.byref(vn))
                vb = ctypes.create_string_buffer(vn.value) if vn.value else None
                if vn.value:
                    self.hpack_result_value(r, i, ctypes.cast(vb, u8p),
                                            vn.value, ctypes.byref(vn))
                hs.append((nb.raw[:nn.value] if nb is not None else b"",
                           vb.raw[:vn.value] if vb is not None else b""))
        self.hpack_result_free(r)
        return status, hs

    def pair(self, client_iw=65535, server_mc=100, cli_ht=4096,
             srv_ht=4096, auto_cli=15, auto_srv=15, cli_mhl=65536):
        cli = self.conn_new(0, 16384, cli_mhl, 100, client_iw)
        srv = self.conn_new(1, 16384, 65536, server_mc, 65535)
        check(cli > 0 and srv > 0, "pair conn handles")
        check(self.conn_set_local_settings_ex(
            cli, cli_ht, 1, 100, client_iw, 16384, cli_mhl) == OK,
            "pair client local settings")
        check(self.conn_set_local_settings_ex(
            srv, srv_ht, 0, server_mc, 65535, 16384, 65536) == OK,
            "pair server local settings")
        if auto_cli != 15:
            check(self.conn_set_auto(cli, auto_cli) == OK, "set client auto")
        if auto_srv != 15:
            check(self.conn_set_auto(srv, auto_srv) == OK, "set server auto")
        check(self.conn_start(cli) == OK and self.conn_start(srv) == OK,
              "pair start")
        cw = self.poll_all(cli)
        sw = self.poll_all(srv)
        check(cw.startswith(b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"),
              "client preface prefix")
        check(self.feed_events(srv, cw)[0] == 0, "pair feed client")
        check(self.feed_events(cli, sw)[0] == 0, "pair feed server")
        sw = self.poll_all(srv)
        cw = self.poll_all(cli)
        if sw:
            check(self.feed_events(cli, sw)[0] == 0, "pair feed server ack")
        if cw:
            check(self.feed_events(srv, cw)[0] == 0, "pair feed client ack")
        return cli, srv


def test_handshake_settings(c):
    check(ctypes.sizeof(Setting) == 16 and Setting.id.offset == 0 and
          Setting.value.offset == 8, "setting struct layout")
    cli = c.conn_new(0, 16384, 65536, 100, 65535)
    srv = c.conn_new(1, 16384, 65536, 100, 65535)
    check(cli > 0 and srv > 0, "handshake conns")
    check(c.conn_get_auto(cli) == 15, "default auto flags")
    check(c.conn_set_local_settings_ex(
        cli, 2048, 1, 50, 49152, 32768, 12345) == OK,
        "client local settings ex")
    check(c.conn_set_local_settings_ex(
        srv, 1024, 0, 7, 60000, 16384, 7777) == OK,
        "server local settings ex")
    check(c.conn_local_setting(cli, 1) == 2048 and
          c.conn_local_setting(cli, 2) == 1 and
          c.conn_local_setting(cli, 3) == 50 and
          c.conn_local_setting(cli, 4) == 49152 and
          c.conn_local_setting(cli, 5) == 32768 and
          c.conn_local_setting(cli, 6) == 12345,
          "local setting getters")
    check(c.conn_peer_setting(cli, 1) == 4096 and
          c.conn_peer_setting(cli, 2) == 1 and
          c.conn_peer_setting(cli, 4) == 65535 and
          c.conn_peer_setting(cli, 5) == 16384,
          "peer setting defaults")
    check(c.conn_start(cli) == OK and c.conn_start(srv) == OK, "start both")
    check(c.conn_start(cli) == OK, "start idempotent")
    cw = c.poll_all(cli)
    sw = c.poll_all(srv)
    pref = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
    check(cw[:24] == pref, "client preface queued")
    cfr = c.parse_frames(cw[24:])
    sfr = c.parse_frames(sw)
    check(cfr and cfr[0][0] == 4 and cfr[0][1] == 0 and
          cfr[0][2] == 0, "client initial SETTINGS frame")
    check(sfr and sfr[0][0] == 4 and sfr[0][1] == 0 and
          sfr[0][2] == 0, "server initial SETTINGS frame")
    check(c.conn_state_flags(cli) & 1, "client started flag")
    check(c.conn_settings_frames_sent(cli) == 1 and
          c.conn_settings_frames_sent(srv) == 1, "settings sent count")
    check(c.feed_events(srv, cw)[0] == 0, "feed client handshake")
    check(c.feed_events(cli, sw)[0] == 0, "feed server handshake")
    evc = c.feed_events(cli, c.poll_all(srv))[4]
    evs = c.feed_events(srv, c.poll_all(cli))[4]
    check(any(e["type"] == 5 and e["flags"] == 1 for e in evc),
          "client receives SETTINGS ACK")
    check(any(e["type"] == 5 and e["flags"] == 1 for e in evs),
          "server receives SETTINGS ACK")
    check(c.conn_settings_frames_acked(cli) == 1 and
          c.conn_settings_frames_acked(srv) == 1, "settings acked count")
    sf = c.conn_state_flags(cli)
    check(sf & 4 and sf & 8 and sf & 16, "handshake state flags")
    check(c.conn_peer_setting(srv, 1) == 2048 and
          c.conn_peer_setting(srv, 2) == 1 and
          c.conn_peer_setting(srv, 3) == 50 and
          c.conn_peer_setting(srv, 4) == 49152 and
          c.conn_peer_setting(srv, 5) == 32768 and
          c.conn_peer_setting(srv, 6) == 12345,
          "server peer settings values")
    check(c.conn_peer_setting(cli, 1) == 1024 and
          c.conn_peer_setting(cli, 2) == 0 and
          c.conn_peer_setting(cli, 3) == 7 and
          c.conn_peer_setting(cli, 4) == 60000 and
          c.conn_peer_setting(cli, 6) == 7777,
          "client peer settings values")

    # Mid-connection SETTINGS array submission and ACK.
    st = (Setting * 3)()
    st[0].id = 1
    st[0].value = 1024
    st[1].id = 3
    st[1].value = 12
    st[2].id = 4
    st[2].value = 70000
    check(c.conn_submit_settings(cli, st, 3) == OK, "submit settings array")
    sw = c.poll_all(cli)
    fr = c.parse_frames(sw)
    check(fr and fr[0][0] == 4 and fr[0][1] == 0 and
          len(fr[0][3]) == 18, "submitted SETTINGS frame")
    rc, _, ec, _, evs = c.feed_events(srv, sw)
    check(rc == 0 and ec == 0 and evs[0]["type"] == 5 and
          evs[0]["settings"] == [(1, 1024), (3, 12), (4, 70000)],
          "settings event values")
    check(c.conn_peer_setting(srv, 1) == 1024 and
          c.conn_peer_setting(srv, 3) == 12 and
          c.conn_peer_setting(srv, 4) == 70000,
          "peer settings updated")
    check(c.conn_local_setting(cli, 1) == 1024 and
          c.conn_local_setting(cli, 3) == 12 and
          c.conn_local_setting(cli, 4) == 70000,
          "local settings updated from submit")
    check(c.conn_settings_frames_sent(cli) == 2, "settings sent incremented")
    ack = c.poll_all(srv)
    check(len(c.parse_frames(ack)) == 1 and c.parse_frames(ack)[0][0] == 4
          and c.parse_frames(ack)[0][1] == 1, "auto SETTINGS ACK")
    c.feed_events(cli, ack)
    check(c.conn_settings_frames_acked(cli) == 2 and
          c.conn_state_flags(cli) & 8, "second settings acked")

    # Explicit local settings helper queues all configured values.
    check(c.conn_set_local_settings(cli, 16384, 5555, 33, 44444) == OK,
          "legacy set_local_settings")
    check(c.conn_local_setting(cli, 3) == 33 and
          c.conn_local_setting(cli, 4) == 44444 and
          c.conn_local_setting(cli, 5) == 16384 and
          c.conn_local_setting(cli, 6) == 5555,
          "legacy set local tracked")
    check(c.conn_submit_local_settings(cli) == OK,
          "submit local settings")
    fr = c.parse_frames(c.poll_all(cli))
    check(len(fr) == 1 and fr[0][0] == 4 and len(fr[0][3]) == 36,
          "six local settings queued")
    c.conn_free(cli)
    c.conn_free(srv)


def test_request_response_multistream(c):
    cli, srv = c.pair()
    sids = []
    paths = [b"/a", b"/b", b"/c"]
    for path in paths:
        arr, refs = c.headers([
            (b":method", b"GET"), (b":scheme", b"http"),
            (b":path", path), (b":authority", b"example.com")])
        sid = c_sz(0)
        check(c.conn_submit_request(cli, arr, 4, True, ctypes.byref(sid)) == OK,
              "submit request")
        sids.append(sid.value)
    check(sids == [1, 3, 5], "client odd stream ids")
    w = c.poll_all(cli)
    rc, _, ec, _, evs = c.feed_events(srv, w)
    check(rc == 0 and ec == 0 and [e["stream"] for e in evs] == sids,
          "server request streams")
    check(all(e["type"] == 2 and e["flags"] & 4 for e in evs),
          "server request HEADERS events")
    check(evs[1]["headers"][2] == (b":path", b"/b"),
          "decoded request path")
    # Raw frame/HPACK cross-check of the emitted HEADERS block.
    fr = c.parse_frames(w)
    check([f[0] for f in fr] == [1, 1, 1], "three HEADERS frames")
    dec = c.hpack_dec_new(4096)
    check(dec > 0, "standalone hpack decoder")
    status, hs = c.decode_hpack(dec, fr[0][3])
    check(status == 0 and hs[0] == (b":method", b"GET") and
          hs[2] == (b":path", b"/a"), "standalone decode of request block")
    c.hpack_dec_free(dec)

    for idx, sid in enumerate(sids):
        arr, refs = c.headers([(b":status", b"200"),
                               (b"x-stream", str(sid).encode())])
        check(c.conn_submit_response(srv, sid, arr, 2, False) == OK,
              "submit response")
        body = paths[idx] * 3
        check(c.submit_data(srv, sid, body, True) == len(body),
              "submit response data")
    w2 = c.poll_all(srv)
    rc, _, ec, _, evs2 = c.feed_events(cli, w2)
    check(rc == 0 and ec == 0, "client response feed")
    check([e["type"] for e in evs2] == [2, 1, 2, 1, 2, 1],
          "response headers/data events")
    check([e["stream"] for e in evs2[::2]] == sids,
          "response stream ids")
    check([e["data"] for e in evs2[1::2]] == [p * 3 for p in paths],
          "response DATA payloads")
    check(all(e["flags"] & 1 for e in evs2[1::2]), "response END_STREAM")
    check(all(e["headers"][0] == (b":status", b"200") for e in evs2[::2]),
          "response status headers")
    for sid in sids:
        check(c.conn_stream_state(cli, sid) == -1 and
              c.conn_stream_state(srv, sid) == -1,
              "closed streams removed")
    c.conn_free(cli)
    c.conn_free(srv)

    # POST body and trailer block.
    cli, srv = c.pair()
    arr, refs = c.headers([
        (b":method", b"POST"), (b":scheme", b"https"),
        (b":path", b"/upload"), (b":authority", b"host")])
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, 4, False, ctypes.byref(sid)) == OK,
          "POST request")
    s = sid.value
    check(c.submit_data(cli, s, b"abc", False) == 3, "POST chunk 1")
    check(c.submit_data(cli, s, b"def", False) == 3, "POST chunk 2")
    arr2, refs2 = c.headers([(b"x-trailer", b"yes")])
    check(c.conn_submit_headers(cli, s, arr2, 1, True) == OK,
          "trailer headers")
    check(c.submit_data(cli, s, b"z", True) < 0,
          "data after queued END_STREAM rejected")
    rc, _, ec, _, evs = c.feed_events(srv, c.poll_all(cli))
    check(rc == 0 and ec == 0, "trailer feed ok")
    check([e["type"] for e in evs] == [2, 1, 1, 2], "trailer event order")
    check(evs[1]["data"] == b"abc" and evs[2]["data"] == b"def",
          "POST payloads")
    check(evs[3]["headers"] == [(b"x-trailer", b"yes")] and
          evs[3]["flags"] & 1, "trailer event and END_STREAM")
    check(c.conn_stream_state(srv, s) == 5, "trailer half-closed remote")
    arr, refs = c.headers([(b":status", b"204")])
    check(c.conn_submit_response(srv, s, arr, 1, True) == OK,
          "server 204 after trailer")
    rc, _, _, _, evs = c.feed_events(cli, c.poll_all(srv))
    check(rc == 0 and evs and evs[0]["type"] == 2 and evs[0]["flags"] & 1,
          "client receives final response")
    c.conn_free(cli)
    c.conn_free(srv)


def test_cached_header_and_block_invalidation(c):
    """Header/block caches must notice in-place input mutation and reuse
    identical blocks across streams in a single feed without losing spans."""
    cli, srv = c.pair()
    arr, refs = c.headers([
        (b":method", b"GET"), (b":scheme", b"http"),
        (b":path", b"/a"), (b":authority", b"example.com")])
    sid1 = c_sz(0)
    check(c.conn_submit_request(cli, arr, 4, True, ctypes.byref(sid1)) == OK,
          "cache test submit 1")
    w1 = c.poll_all(cli)
    # Mutate the caller's value bytes in place with the same length; the
    # validated-header and encoded-block caches must detect the change.
    ctypes.memmove(refs[2][1], b"/x", 2)
    sid2 = c_sz(0)
    check(c.conn_submit_request(cli, arr, 4, True, ctypes.byref(sid2)) == OK,
          "cache test submit 2")
    w2 = c.poll_all(cli)
    rc, _, ec, _, ev1 = c.feed_events(srv, w1)
    check(rc == 0 and ec == 0 and ev1[0]["headers"][2] == (b":path", b"/a"),
          "cache test path a")
    rc, _, ec, _, ev2 = c.feed_events(srv, w2)
    check(rc == 0 and ec == 0 and ev2[0]["headers"][2] == (b":path", b"/x"),
          "cache test in-place mutation path x")
    # Three identical requests in one drain/feed exercise repeated-block
    # reuse on the receiver within a single feed.
    sids = []
    for _ in range(3):
        sid = c_sz(0)
        check(c.conn_submit_request(cli, arr, 4, True, ctypes.byref(sid)) == OK,
              "cache test repeat submit")
        sids.append(sid.value)
    w3 = c.poll_all(cli)
    rc, _, ec, _, ev3 = c.feed_events(srv, w3)
    check(rc == 0 and ec == 0 and [e["stream"] for e in ev3] == sids,
          "cache test repeated streams")
    check(all(e["headers"][2] == (b":path", b"/x") for e in ev3),
          "cache test repeated headers accessors")
    # A later different block must still decode and replace the memo.
    ctypes.memmove(refs[2][1], b"/y", 2)
    sid6 = c_sz(0)
    check(c.conn_submit_request(cli, arr, 4, True, ctypes.byref(sid6)) == OK,
          "cache test submit y")
    w4 = c.poll_all(cli)
    rc, _, ec, _, ev4 = c.feed_events(srv, w4)
    check(rc == 0 and ec == 0 and ev4[0]["headers"][2] == (b":path", b"/y"),
          "cache test memo invalidation")
    # Different length/values through the same header array must not reuse.
    arr2, refs2 = c.headers([
        (b":method", b"POST"), (b":scheme", b"http"),
        (b":path", b"/longer/path"), (b":authority", b"example.com")])
    sid7 = c_sz(0)
    check(c.conn_submit_request(cli, arr2, 4, True, ctypes.byref(sid7)) == OK,
          "cache test submit post")
    w5 = c.poll_all(cli)
    rc, _, ec, _, ev5 = c.feed_events(srv, w5)
    check(rc == 0 and ec == 0 and ev5[0]["headers"][0] == (b":method", b"POST") and
          ev5[0]["headers"][2] == (b":path", b"/longer/path"),
          "cache test changed header list")
    c.conn_free(cli)
    c.conn_free(srv)


def test_negative_window_blocks_pending(c):
    """A stream send window driven negative by peer SETTINGS must block
    queued DATA until a WINDOW_UPDATE credits it again."""
    cli, srv = c.pair(client_iw=4)
    req, _ = c.headers([
        (b":method", b"GET"), (b":scheme", b"http"),
        (b":path", b"/"), (b":authority", b"example.com")])
    sid = c_sz(0)
    check(c.conn_submit_request(cli, req, 4, True, ctypes.byref(sid)) == OK,
          "negative window request")
    rc, _, _, _, _ = c.feed_events(srv, c.poll_all(cli))
    check(rc == 0, "negative window request feed")
    st, _ = c.headers([(b":status", b"200")])
    check(c.conn_submit_response(srv, sid.value, st, 1, False) == OK,
          "negative window response headers")
    check(c.submit_data(srv, sid.value, b"ab", False) == 2,
          "negative window first data")
    c.poll_all(srv)
    # Lower peer INITIAL_WINDOW_SIZE by 3: stream send window 2 -> -1.
    sett = (Setting * 1)()
    sett[0].id = 4
    sett[0].value = 1
    check(c.conn_submit_settings(cli, sett, 1) == OK,
          "negative window lower setting")
    rc, _, _, _, _ = c.feed_events(srv, c.poll_all(cli))
    check(rc == 0, "negative window setting feed")
    c.poll_all(srv)  # drain the automatic SETTINGS ACK
    check(c.submit_data(srv, sid.value, b"cd", False) == 2,
          "negative window pending data accepted")
    check(c.poll_all(srv) == b"", "negative window blocks pending DATA")
    # Credit 10 bytes with WINDOW_UPDATE on the stream.
    check(c.conn_submit_window_update(cli, sid.value, 10) == OK,
          "negative window credit")
    rc, _, _, _, _ = c.feed_events(srv, c.poll_all(cli))
    check(rc == 0, "negative window credit feed")
    fr = c.parse_frames(c.poll_all(srv))
    check(len(fr) == 1 and fr[0][0] == 0 and fr[0][3] == b"cd",
          "negative window pending DATA emitted after credit")
    c.conn_free(cli)
    c.conn_free(srv)


def test_continuation_and_split(c):
    big = b"v" * 20000
    cli, srv = c.pair()
    arr, refs = c.headers([
        (b":method", b"GET"), (b":scheme", b"http"), (b":path", b"/big"),
        (b":authority", b"x"), (b"x-big", big)])
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, 5, True, ctypes.byref(sid)) == OK,
          "large header request")
    w = c.poll_all(cli)
    fr = c.parse_frames(w)
    check(fr[0][0] == 1 and fr[0][1] & 4 == 0, "HEADERS without END_HEADERS")
    check(len(fr) > 1 and all(f[0] == 9 for f in fr[1:]),
          "CONTINUATION frames follow")
    check(fr[-1][1] & 4 and not any(f[1] & 4 for f in fr[:-1]),
          "END_HEADERS only on final CONTINUATION")
    total = sum(len(f[3]) for f in fr)
    check(total > 16384, "header block spans frames")
    rc, _, ec, _, evs = c.feed_events(srv, w)
    check(rc == 0 and ec == 0 and evs[0]["type"] == 2 and
          evs[0]["headers"][4][1] == big, "large header decoded")
    check(c.conn_stream_state(srv, sid.value) == 5, "large request state")

    # Split feeds across header continuation / frame boundaries.
    cli2, srv2 = c.pair()
    arr, refs = c.headers([
        (b":method", b"GET"), (b":scheme", b"http"), (b":path", b"/big"),
        (b":authority", b"x"), (b"x-big", big)])
    sid2 = c_sz(0)
    check(c.conn_submit_request(cli2, arr, 5, True, ctypes.byref(sid2)) == OK,
          "split request submit")
    w2 = c.poll_all(cli2)
    pos = 0
    all_evs = []
    steps = [1, 13, 4096, 777, 8191]
    step_idx = 0
    while pos < len(w2):
        step = steps[step_idx % len(steps)]
        chunk = w2[pos:pos + step]
        pos += len(chunk)
        rc, _, _, _, evs = c.feed_events(srv2, chunk)
        check(rc == 0, "split feed status")
        all_evs.extend(evs)
        step_idx += 1
    hdr_evs = [e for e in all_evs if e["type"] == 2]
    check(len(hdr_evs) == 1 and hdr_evs[0]["headers"][4][1] == big and
          hdr_evs[0]["flags"] & 1, "split continuation decoded")

    # Large response headers also split into CONTINUATION.
    arr, refs = c.headers([(b":status", b"200"), (b"x-resp-big", big)])
    check(c.conn_submit_response(srv, sid.value, arr, 2, True) == OK,
          "large response headers")
    w3 = c.poll_all(srv)
    fr3 = c.parse_frames(w3)
    check(fr3[0][0] == 1 and fr3[0][1] & 1 and fr3[0][1] & 4 == 0,
          "response HEADERS END_STREAM without END_HEADERS")
    check(any(f[0] == 9 and f[1] & 4 for f in fr3),
          "response CONTINUATION END_HEADERS")
    rc, _, _, _, evs = c.feed_events(cli, w3)
    check(rc == 0 and evs and evs[0]["type"] == 2 and
          evs[0]["headers"][1][1] == big and evs[0]["flags"] & 1,
          "client decodes large response")
    c.conn_free(cli)
    c.conn_free(srv)
    c.conn_free(cli2)
    c.conn_free(srv2)


def test_sensitive_flags(c):
    cli, srv = c.pair()
    arr, refs = c.headers([(b"x-secret", b"top-secret", 1)])
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, 1, False, ctypes.byref(sid)) == OK,
          "never-index header submit")
    w = c.poll_all(cli)
    fr = c.parse_frames(w)
    check(fr[0][0] == 1 and fr[0][3][0] & 0xf0 == 0x10,
          "never-index representation prefix 0001")
    arr, refs = c.headers([(b"x-secret", b"no-index", 2)])
    sid2 = c_sz(0)
    check(c.conn_submit_request(cli, arr, 1, False, ctypes.byref(sid2)) == OK,
          "without-index header submit")
    w2 = c.poll_all(cli)
    fr2 = c.parse_frames(w2)
    check(fr2[0][0] == 1 and fr2[0][3][0] & 0xf0 == 0x00,
          "without-index representation prefix 0000")
    # Sensitive headers are never inserted into the dynamic table, so the
    # third (default policy) request still starts with a literal name.
    arr, refs = c.headers([(b":method", b"GET"), (b":scheme", b"http"),
                           (b":path", b"/flags"), (b":authority", b"x"),
                           (b"x-secret", b"plain")])
    sid3 = c_sz(0)
    check(c.conn_submit_request(cli, arr, 5, True, ctypes.byref(sid3)) == OK,
          "default-policy header submit")
    w3 = c.poll_all(cli)
    rc, _, _, _, evs = c.feed_events(srv, w3)
    check(rc == 0 and evs and evs[0]["type"] == 2 and
          evs[0]["headers"][4] == (b"x-secret", b"plain"),
          "sensitive headers delivered with values")
    c.conn_free(cli)
    c.conn_free(srv)


def test_flow_control(c):
    # Automatic replenishment resumes queued DATA after WINDOW_UPDATE.
    cli, srv = c.pair(client_iw=2048)
    arr, refs = c.headers([
        (b":method", b"GET"), (b":scheme", b"http"),
        (b":path", b"/big"), (b":authority", b"x")])
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, 4, True, ctypes.byref(sid)) == OK,
          "flow request")
    s = sid.value
    check(c.feed_events(srv, c.poll_all(cli))[0] == 0, "flow request feed")
    check(c.conn_peer_window(srv, s) == 2048 and
          c.conn_peer_window(srv, 0) == 65535, "initial peer windows")
    arr, refs = c.headers([(b":status", b"200")])
    check(c.conn_submit_response(srv, s, arr, 1, False) == OK,
          "flow response headers")
    check(c.submit_data(srv, s, b"A" * 5000, False) == 5000,
          "flow data accepted")
    w = c.poll_all(srv)
    fr = c.parse_frames(w)
    sent = sum(len(f[3]) for f in fr if f[0] == 0)
    check(sent == 2048, f"first flow chunk 2048 (got {sent})")
    check(c.conn_peer_window(srv, s) == 0, "stream window exhausted")
    check(c.conn_peer_window(srv, 0) == 65535 - 2048, "conn window deducted")
    check(c.conn_outgoing_len(srv) == 0, "blocked data not emitted yet")
    rc, _, _, _, evs = c.feed_events(cli, w)
    check(rc == 0 and evs[-1]["type"] == 1 and len(evs[-1]["data"]) == 2048,
          "client receives first chunk")
    total = 2048
    rounds = 0
    while total < 5000 and rounds < 10:
        wu = c.poll_all(cli)
        wfr = c.parse_frames(wu)
        check(len(wfr) >= 1 and all(f[0] == 8 for f in wfr),
              "client auto WINDOW_UPDATE")
        check(any(f[2] == s and int.from_bytes(f[3], "big") == 2048
                  for f in wfr), "stream WINDOW_UPDATE increment")
        check(not any(f[2] == 0 for f in wfr),
              "connection window still above threshold")
        check(c.feed_events(srv, wu)[0] == 0, "server gets WINDOW_UPDATE")
        w2 = c.poll_all(srv)
        fr2 = c.parse_frames(w2)
        sent2 = sum(len(f[3]) for f in fr2 if f[0] == 0)
        check(0 < sent2 <= 2048, "queued DATA resumed after WINDOW_UPDATE")
        rc, _, _, _, evs2 = c.feed_events(cli, w2)
        got = sum(len(e.get("data", b"")) for e in evs2)
        check(rc == 0 and got == sent2, "client receives resumed DATA")
        total += got
        rounds += 1
    check(total == 5000, "all flow-controlled DATA delivered")
    c.conn_free(cli)
    c.conn_free(srv)

    # Explicit mode: automatic ACKs/WU off, explicit WINDOW_UPDATE.
    cli, srv = c.pair(client_iw=2048, auto_cli=0, auto_srv=0)
    arr, refs = c.headers([
        (b":method", b"GET"), (b":scheme", b"http"),
        (b":path", b"/x"), (b":authority", b"x")])
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, 4, True, ctypes.byref(sid)) == OK,
          "explicit request")
    s = sid.value
    check(c.feed_events(srv, c.poll_all(cli))[0] == 0, "explicit feed req")
    arr, refs = c.headers([(b":status", b"200")])
    check(c.conn_submit_response(srv, s, arr, 1, False) == OK,
          "explicit response")
    check(c.submit_data(srv, s, b"B" * 3000, True) == 3000,
          "explicit data accepted")
    w = c.poll_all(srv)
    fr = c.parse_frames(w)
    check(sum(len(f[3]) for f in fr if f[0] == 0) == 2048,
          "explicit first chunk")
    rc, _, _, _, _ = c.feed_events(cli, w)
    check(rc == 0 and c.conn_outgoing_len(cli) == 0,
          "no automatic WINDOW_UPDATE when disabled")
    check(c.conn_local_window(cli, s) == 0, "local stream window drained")
    check(c.conn_submit_window_update(cli, s, 2048) == OK,
          "explicit stream WINDOW_UPDATE")
    check(c.conn_local_window(cli, s) == 2048, "local window accounted")
    wu = c.poll_all(cli)
    check(c.parse_frames(wu)[0][0] == 8, "explicit WU frame")
    check(c.feed_events(srv, wu)[0] == 0, "server explicit WU feed")
    w2 = c.poll_all(srv)
    check(sum(len(f[3]) for f in c.parse_frames(w2) if f[0] == 0) == 952,
          "explicit resumed remainder")
    check(c.feed_events(cli, w2)[0] == 0, "explicit resumed feed")
    c.conn_free(cli)
    c.conn_free(srv)

    # SETTINGS_INITIAL_WINDOW_SIZE increase adjusts existing stream windows.
    cli, srv = c.pair(client_iw=2048)
    arr, refs = c.headers([
        (b":method", b"GET"), (b":scheme", b"http"),
        (b":path", b"/iw"), (b":authority", b"x")])
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, 4, True, ctypes.byref(sid)) == OK,
          "iw request")
    s = sid.value
    check(c.feed_events(srv, c.poll_all(cli))[0] == 0, "iw request feed")
    check(c.conn_peer_window(srv, s) == 2048, "iw initial stream window")
    st = (Setting * 1)()
    st[0].id = 4
    st[0].value = 4096
    check(c.conn_submit_settings(cli, st, 1) == OK, "iw settings submit")
    check(c.feed_events(srv, c.poll_all(cli))[0] == 0, "iw settings feed")
    check(c.conn_peer_window(srv, s) == 4096 and
          c.conn_peer_setting(srv, 4) == 4096,
          "existing stream window adjusted by SETTINGS delta")
    c.conn_free(cli)
    c.conn_free(srv)

    # Padded DATA from the peer: event payload excludes padding.
    cli, srv = c.pair()
    arr, refs = c.headers([
        (b":method", b"POST"), (b":scheme", b"http"),
        (b":path", b"/pad"), (b":authority", b"x")])
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, 4, False, ctypes.byref(sid)) == OK,
          "pad request")
    s = sid.value
    check(c.feed_events(srv, c.poll_all(cli))[0] == 0, "pad request feed")
    payload = b"\x04hi\x00\x00\x00\x00"
    frame = b"\x00\x00\x07\x00\x08" + s.to_bytes(4, "big") + payload
    rc, _, ec, _, evs = c.feed_events(srv, frame)
    check(rc == 0 and ec == 0 and evs[0]["type"] == 1 and
          evs[0]["data"] == b"hi", "padded DATA payload")
    c.conn_free(cli)
    c.conn_free(srv)


def test_ping_rst_goaway(c):
    cli, srv = c.pair()
    opq = 0x0102030405060708
    check(c.conn_submit_ping(cli, opq, False) == OK, "submit ping")
    fr = c.parse_frames(c.poll_all(cli))
    check(len(fr) == 1 and fr[0][0] == 6 and fr[0][1] == 0 and
          fr[0][3] == opq.to_bytes(8, "big"), "ping frame bytes")
    # Recreate the same wire bytes via a second ping and feed the peer.
    check(c.conn_submit_ping(cli, opq, False) == OK, "second ping")
    w = c.poll_all(cli)
    rc, _, _, _, evs = c.feed_events(srv, w)
    check(rc == 0 and evs[0]["type"] == 7 and evs[0]["opaque"] == opq and
          evs[0]["flags"] == 0, "peer ping event")
    ack = c.poll_all(srv)
    afr = c.parse_frames(ack)
    check(len(afr) == 1 and afr[0][0] == 6 and afr[0][1] == 1 and
          afr[0][3] == opq.to_bytes(8, "big"), "auto PING ACK bytes")
    rc, _, _, _, evs = c.feed_events(cli, ack)
    check(rc == 0 and evs[0]["type"] == 7 and evs[0]["flags"] == 1 and
          evs[0]["opaque"] == opq, "ping ack event")
    c.conn_free(cli)
    c.conn_free(srv)

    # Explicit ping ack and settings ack with auto disabled.
    cli, srv = c.pair(auto_cli=0, auto_srv=0)
    # initial settings were not auto-acked due to auto=0; send explicit ack.
    check(c.conn_submit_settings_ack(cli) == OK, "explicit settings ack")
    ack = c.parse_frames(c.poll_all(cli))
    check(len(ack) == 1 and ack[0][0] == 4 and ack[0][1] == 1 and
          ack[0][3] == b"", "explicit settings ACK bytes")
    check(c.feed_events(srv, c.poll_all(cli) or b"")[0] == 0,
          "empty feed ok")
    check(c.conn_submit_ping(cli, 0, True) == OK, "explicit ping ack")
    pfr = c.parse_frames(c.poll_all(cli))
    check(pfr[0][0] == 6 and pfr[0][1] == 1, "explicit PING ACK")
    c.conn_free(cli)
    c.conn_free(srv)

    # RST_STREAM purges pending DATA and closes the stream.
    cli, srv = c.pair(client_iw=1024, auto_cli=0)
    arr, refs = c.headers([
        (b":method", b"GET"), (b":scheme", b"http"),
        (b":path", b"/rst"), (b":authority", b"x")])
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, 4, True, ctypes.byref(sid)) == OK,
          "rst request")
    s = sid.value
    check(c.feed_events(srv, c.poll_all(cli))[0] == 0, "rst request feed")
    arr, refs = c.headers([(b":status", b"200")])
    check(c.conn_submit_response(srv, s, arr, 1, False) == OK, "rst response")
    check(c.submit_data(srv, s, b"R" * 3000, False) == 3000, "rst data queued")
    first = c.poll_all(srv)
    check(sum(len(f[3]) for f in c.parse_frames(first) if f[0] == 0) == 1024,
          "rst first chunk")
    check(c.conn_submit_rst_stream(srv, s, 8) == OK, "submit RST_STREAM")
    rst = c.parse_frames(c.poll_all(srv))
    check(rst and rst[0][0] == 3 and rst[0][2] == s and
          rst[0][3] == (8).to_bytes(4, "big"),
          "RST_STREAM frame bytes and queued DATA purge")
    check(c.conn_stream_state(srv, s) == -1, "reset stream removed")
    check(c.feed_events(cli, rst[0][0:0] or b"")[0] == 0, "empty feed")
    # Build a standalone RST frame to feed client for event check.
    rstwire = b"\x00\x00\x04\x03\x00" + s.to_bytes(4, "big") + \
        (8).to_bytes(4, "big")
    rc, _, _, _, evs = c.feed_events(cli, rstwire)
    check(rc == 0 and evs[0]["type"] == 4 and evs[0]["stream"] == s and
          evs[0]["aux1"] == 8, "peer receives RST event")
    check(c.conn_submit_rst_stream(srv, s, 8) < 0,
          "RST on closed stream rejected")
    c.conn_free(cli)
    c.conn_free(srv)

    # GOAWAY submission and refusal of new local streams.
    cli, srv = c.pair()
    dbg = b"bye"
    dbuf = ctypes.create_string_buffer(dbg)
    check(c.conn_submit_goaway(cli, 1, 0, ctypes.cast(dbuf, u8p), 3) == OK,
          "submit goaway")
    w = c.poll_all(cli)
    gfr = c.parse_frames(w)
    check(len(gfr) == 1 and gfr[0][0] == 7 and
          gfr[0][3][:4] == (1).to_bytes(4, "big") and
          gfr[0][3][4:8] == (0).to_bytes(4, "big") and
          gfr[0][3][8:] == dbg, "GOAWAY frame bytes")
    check(c.conn_state_flags(cli) & 32, "GOAWAY sent flag")
    rc, _, _, _, evs = c.feed_events(srv, w)
    check(rc == 0 and evs[0]["type"] == 8 and evs[0]["aux1"] == 1 and
          evs[0]["aux2"] == 0 and evs[0]["debug"] == dbg,
          "GOAWAY event")
    check(c.conn_state_flags(srv) & 64, "GOAWAY received flag")
    arr, refs = c.headers([(b":method", b"GET"), (b":scheme", b"http"),
                           (b":path", b"/"), (b":authority", b"x")])
    sid = c_sz(0)
    rc = c.conn_submit_request(cli, arr, 4, True, ctypes.byref(sid))
    check(rc == -100 - 7, "new stream refused after GOAWAY")
    check(c.conn_last_error(cli) == -100 - 7, "last error recorded")
    c.conn_free(cli)
    c.conn_free(srv)

    # Connection error queues GOAWAY automatically.
    cli, srv = c.pair()
    bad = b"\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    rc, _, ec, _, _ = c.feed_events(srv, bad)
    check(rc == 2 and ec == 1, "connection error returned")
    check(c.conn_error_code(srv) == 1 and
          c.conn_state_flags(srv) & 128, "connection error accessor")
    ag = c.parse_frames(c.poll_all(srv))
    check(ag and ag[0][0] == 7 and
          ag[0][3][4:8] == (1).to_bytes(4, "big"),
          "automatic GOAWAY on connection error")
    check(c.conn_state_flags(srv) & 32, "auto GOAWAY sent flag")
    c.conn_free(cli)
    c.conn_free(srv)


def test_poll_partial(c):
    cli, srv = c.pair()
    big = b"z" * 20000
    arr, refs = c.headers([
        (b":method", b"GET"), (b":scheme", b"http"), (b":path", b"/"),
        (b":authority", b"x"), (b"x-big", big)])
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, 5, True, ctypes.byref(sid)) == OK,
          "partial poll request")
    pending = c.conn_outgoing_len(cli)
    check(pending > 0, "outgoing_len positive")
    n = c_sz(0)
    rc = c.conn_poll(cli, None, 0, ctypes.byref(n))
    check(rc == TOO_SMALL and n.value == pending, "poll size query")
    check(c.conn_poll(cli, None, 4, ctypes.byref(n)) == INVALID,
          "poll null out cap>0 invalid")
    check(c.conn_poll(cli, None, 0, None) == INVALID,
          "poll null out_len invalid")
    buf = ctypes.create_string_buffer(5)
    rc = c.conn_poll(cli, ctypes.cast(buf, u8p), 0, ctypes.byref(n))
    check(rc == OK and n.value == 0 and c.conn_outgoing_len(cli) == pending,
          "poll cap 0 does not consume")
    rc = c.conn_poll(cli, ctypes.cast(buf, u8p), 5, ctypes.byref(n))
    check(rc == OK and n.value == 5, "partial poll copies five bytes")
    prefix = buf.raw[:5]
    rest = c.poll_all(cli, cap=7)
    check(len(rest) + 5 == pending, "partial poll drains exactly")
    # Verify the partial bytes are a valid frame prefix (a HEADERS frame).
    check(int.from_bytes(prefix[:3], "big") > 0 and prefix[3] == 1,
          "partial poll frame prefix")
    cli2, srv2 = c.pair()
    arr, refs = c.headers([
        (b":method", b"GET"), (b":scheme", b"http"), (b":path", b"/"),
        (b":authority", b"x"), (b"x-big", big)])
    sid2 = c_sz(0)
    check(c.conn_submit_request(cli2, arr, 5, True, ctypes.byref(sid2)) == OK,
          "partial poll fresh request")
    wire = c.poll_all(cli2, cap=3)
    rc, _, _, _, evs = c.feed_events(srv2, wire)
    check(rc == 0 and evs and len(evs[0]["headers"][4][1]) == 20000,
          "partial polled wire decodes")
    c.conn_free(cli)
    c.conn_free(srv)
    c.conn_free(cli2)
    c.conn_free(srv2)


def test_explicit_auto_and_hpack_sync(c):
    # Auto disabled: no ACK for SETTINGS/PING, no WU on DATA, no GOAWAY.
    cli, srv = c.pair(auto_cli=0, auto_srv=0)
    check(c.conn_get_auto(cli) == 0, "auto disabled getter")
    check(c.conn_submit_settings_ack(srv) == OK, "explicit settings ack")
    ack = c.poll_all(srv)
    check(len(ack) == 9 and c.parse_frames(ack)[0][0] == 4 and
          c.parse_frames(ack)[0][1] == 1, "ack frame 9 bytes")
    check(c.feed_events(cli, ack)[0] == 0, "client gets manual ack")
    check(c.conn_state_flags(cli) & 8, "manual ack marks acked")
    check(c.conn_submit_ping(srv, 0, True) == OK, "explicit ping ack")
    check(c.parse_frames(c.poll_all(srv))[0][1] == 1, "explicit ping ack frame")
    # Feed a non-ACK PING; no automatic ACK should be queued.
    pingwire = b"\x00\x00\x08\x06\x00\x00\x00\x00\x00" + \
        bytes.fromhex("0011223344556677")
    rc, _, _, _, evs = c.feed_events(srv, pingwire)
    check(rc == 0 and evs[0]["type"] == 7 and
          evs[0]["opaque"] == 0x0011223344556677 and
          c.conn_outgoing_len(srv) == 0, "no auto ping ack")
    # SETTINGS from peer with auto off: applied but not acked.
    st = (Setting * 1)()
    st[0].id = 1
    st[0].value = 0
    check(c.conn_submit_settings(cli, st, 1) == OK, "client settings ht=0")
    sw = c.poll_all(cli)
    check(c.feed_events(srv, sw)[0] == 0, "feed ht=0 setting")
    check(c.conn_peer_setting(srv, 1) == 0 and c.conn_local_setting(cli, 1) == 0,
          "header table setting synced")
    check(c.conn_outgoing_len(srv) == 0, "no auto settings ack")
    # Server encoder must emit a dynamic table size update (0) and client
    # decoder (local max 0) accepts the response.
    arr, refs = c.headers([(b":method", b"GET"), (b":scheme", b"http"),
                           (b":path", b"/"), (b":authority", b"x")])
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, 4, True, ctypes.byref(sid)) == OK,
          "ht request")
    s = sid.value
    check(c.feed_events(srv, c.poll_all(cli))[0] == 0, "ht request feed")
    arr, refs = c.headers([(b":status", b"200"), (b"x-custom", b"value")])
    check(c.conn_submit_response(srv, s, arr, 2, True) == OK,
          "ht response")
    w = c.poll_all(srv)
    fr = c.parse_frames(w)
    check(fr[0][0] == 1 and fr[0][3][0] & 0xe0 == 0x20 and
          fr[0][3][0] == 0x20, "encoder table size update 0 emitted")
    rc, _, ec, _, evs = c.feed_events(cli, w)
    check(rc == 0 and ec == 0 and evs[0]["type"] == 2 and
          evs[0]["headers"] == [(b":status", b"200"), (b"x-custom", b"value")],
          "client decodes response under header_table_size=0")
    c.conn_free(cli)
    c.conn_free(srv)

    # Local header table setting > default and peer synchronization.
    cli, srv = c.pair(cli_ht=8192, srv_ht=4096)
    check(c.conn_local_setting(cli, 1) == 8192 and
          c.conn_peer_setting(srv, 1) == 8192,
          "header table local/peer setting")
    arr, refs = c.headers([(b":method", b"GET"), (b":scheme", b"http"),
                           (b":path", b"/"), (b":authority", b"x"),
                           (b"x-rep", b"repeat-me")])
    for _ in range(2):
        sid = c_sz(0)
        check(c.conn_submit_request(cli, arr, 5, True, ctypes.byref(sid)) == OK,
              "sync request")
        check(c.feed_events(srv, c.poll_all(cli))[0] == 0, "sync feed")
        arr2, refs2 = c.headers([(b":status", b"200")])
        check(c.conn_submit_response(srv, sid.value, arr2, 1, True) == OK,
              "sync response")
        check(c.feed_events(cli, c.poll_all(srv))[0] == 0, "sync response feed")
    c.conn_free(cli)
    c.conn_free(srv)


def test_limits_and_errors(c):
    # Peer MAX_CONCURRENT_STREAMS advertised by server limits client submits.
    cli, srv = c.pair(server_mc=1)
    check(c.conn_peer_setting(cli, 3) == 1, "peer max concurrent setting")
    arr, refs = c.headers([(b":method", b"GET"), (b":scheme", b"http"),
                           (b":path", b"/1"), (b":authority", b"x")])
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, 4, False, ctypes.byref(sid)) == OK,
          "first concurrent request")
    rc = c.conn_submit_request(cli, arr, 4, False, ctypes.byref(c_sz(0)))
    check(rc == -100 - 7, "second concurrent request refused")
    check(c.conn_last_error(cli) == -100 - 7, "refused last error")
    c.conn_free(cli)
    c.conn_free(srv)

    # Invalid arguments, roles, headers and handles.
    cli, srv = c.pair()
    arr, refs = c.headers([(b":method", b"GET"), (b":scheme", b"http"),
                           (b":path", b"/"), (b":authority", b"x")])
    check(c.conn_submit_request(srv, arr, 4, True, ctypes.byref(c_sz(0))) == INVALID,
          "server cannot submit_request")
    check(c.conn_submit_response(cli, 1, arr, 4, True) == INVALID,
          "client cannot submit_response")
    check(c.conn_submit_response(srv, 1, arr, 4, True) < 0,
          "response on unknown stream rejected")
    check(c.submit_data(cli, 99, b"x", True) < 0,
          "data on unknown stream rejected")
    check(c.conn_submit_data(cli, 1, None, 4, True) == INVALID,
          "null data pointer rejected")
    check(c.conn_submit_headers(cli, 0, arr, 4, True) == INVALID,
          "stream id 0 generic headers rejected")
    # Invalid header syntax / flags.
    bad_upper, _r1 = c.headers([(b":method", b"GET"), (b"Bad-Name", b"x")])
    check(c.conn_submit_request(cli, bad_upper, 2, True, ctypes.byref(c_sz(0)))
          == INVALID, "uppercase header name rejected")
    bad_order, _r2 = c.headers([(b":method", b"GET"), (b"x", b"y"),
                                (b":path", b"/")])
    check(c.conn_submit_request(cli, bad_order, 3, True, ctypes.byref(c_sz(0)))
          == INVALID, "pseudo after regular rejected")
    bad_val, _r3 = c.headers([(b"x", b"bad\nvalue")])
    check(c.conn_submit_request(cli, bad_val, 1, True, ctypes.byref(c_sz(0)))
          == INVALID, "CR/LF header value rejected")
    bad_flags, _r4 = c.headers([(b"x", b"y", 4)])
    check(c.conn_submit_request(cli, bad_flags, 1, True, ctypes.byref(c_sz(0)))
          == INVALID, "unknown header flags rejected")
    check(c.conn_submit_request(cli, None, 1, True, ctypes.byref(c_sz(0)))
          == INVALID, "null headers with count rejected")
    check(c.conn_submit_request(cli, arr, 4, True, None) == OK,
          "submit_request null out id allowed")
    c.poll_all(cli)
    c.conn_free(cli)
    c.conn_free(srv)

    # Settings validation.
    cli, srv = c.pair()
    st = (Setting * 1)()
    st[0].id = 2   # ENABLE_PUSH=1 from server is a protocol error
    st[0].value = 1
    check(c.conn_submit_settings(cli, st, 1) == OK,
          "client enable_push=1 allowed")
    c.poll_all(cli)
    check(c.conn_submit_settings(srv, st, 1) == -100 - 1,
          "server enable_push=1 rejected")
    st[0].id = 4
    st[0].value = 1 << 31
    check(c.conn_submit_settings(cli, st, 1) == -100 - 3,
          "initial_window_size out of range rejected")
    st[0].id = 5
    st[0].value = 100
    check(c.conn_submit_settings(cli, st, 1) == -100 - 1,
          "max_frame_size out of range rejected")
    st[0].id = 1
    st[0].value = 1 << 40
    check(c.conn_submit_settings(cli, st, 1) == INVALID,
          "setting value > u32 rejected")
    check(c.conn_submit_settings(cli, None, 1) == INVALID,
          "null settings rejected")
    c.conn_free(cli)
    c.conn_free(srv)

    # Invalid handles across the new API.
    check(c.conn_set_local_settings_ex(0, 4096, 1, 1, 65535, 16384, 65536)
          == INVALID, "invalid handle settings ex")
    hcheck = c.conn_new(0, 16384, 65536, 100, 65535)
    check(c.conn_set_local_settings_ex(hcheck, 1 << 32, 1, 1, 65535,
                                       16384, 65536) == INVALID,
          "invalid header table setting")
    check(c.conn_set_local_settings_ex(hcheck, 4096, 2, 1, 65535,
                                       16384, 65536) == INVALID,
          "invalid enable_push setting")
    c.conn_free(hcheck)
    check(c.conn_set_auto(0, 0) == INVALID, "invalid set_auto")
    check(c.conn_get_auto(0) == 0, "invalid get_auto")
    check(c.conn_local_setting(0, 1) == 0 and c.conn_peer_setting(0, 1) == 0,
          "invalid setting getters")
    check(c.conn_state_flags(0) == 0 and c.conn_error_code(0) == -1 and
          c.conn_last_error(0) == -1, "invalid state/error getters")
    check(c.conn_settings_frames_sent(0) == 0 and
          c.conn_settings_frames_acked(0) == 0, "invalid settings counts")
    check(c.conn_local_window(0, 0) == -1, "invalid local window")
    check(c.conn_start(0) == INVALID and c.conn_queue_preface(0) == INVALID,
          "invalid start/preface")
    check(c.conn_submit_settings(0, None, 0) == INVALID, "invalid submit settings")
    check(c.conn_submit_local_settings(0) == INVALID, "invalid local settings")
    check(c.conn_submit_settings_ack(0) == INVALID, "invalid settings ack")
    check(c.conn_submit_ping(0, 0, False) == INVALID, "invalid ping")
    check(c.conn_submit_goaway(0, 0, 0, None, 0) == INVALID, "invalid goaway")
    check(c.conn_submit_rst_stream(0, 1, 0) == INVALID, "invalid rst")
    check(c.conn_submit_window_update(0, 0, 1) == INVALID, "invalid wu")
    check(c.conn_submit_priority(0, 1, False, 0, 0) == INVALID, "invalid prio")
    check(c.conn_submit_headers(0, 1, arr, 4, True) == INVALID,
          "invalid submit headers")
    check(c.conn_submit_request(0, arr, 4, True, None) == INVALID,
          "invalid submit request")
    check(c.conn_submit_response(0, 1, arr, 4, True) == INVALID,
          "invalid submit response")
    check(c.conn_submit_data(0, 1, None, 0, True) == INVALID,
          "invalid submit data")
    check(c.conn_outgoing_len(0) == 0, "invalid outgoing_len")
    check(c.conn_poll(0, None, 0, ctypes.byref(c_sz(0))) == INVALID,
          "invalid poll")
    # Server preface queue is rejected; client queue is idempotent.
    cli = c.conn_new(0, 16384, 65536, 100, 65535)
    srv = c.conn_new(1, 16384, 65536, 100, 65535)
    check(c.conn_queue_preface(srv) == INVALID, "server queue_preface rejected")
    check(c.conn_queue_preface(cli) == OK and
          c.conn_queue_preface(cli) == OK, "client queue_preface idempotent")
    check(c.poll_all(cli) == b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n",
          "queued preface bytes")
    check(c.conn_submit_priority(cli, 1, True, 0, 15) == OK,
          "priority submit on idle stream")
    prio = c.parse_frames(c.poll_all(cli))
    check(prio[0][0] == 2 and prio[0][2] == 1 and
          prio[0][3][0] & 0x80 and prio[0][3][4] == 15, "priority frame")
    check(c.conn_submit_priority(cli, 1, False, 1, 15) == -100 - 1,
          "priority self-dependency rejected")
    check(c.conn_submit_window_update(cli, 0, 0) == -100 - 1,
          "window_update increment 0 rejected")
    c.conn_free(cli)
    c.conn_free(srv)


def main():
    if not os.path.exists(LIB):
        raise SystemExit(f"missing shared library {LIB}; run make lib")
    c = DriverCapi(LIB)
    test_handshake_settings(c)
    test_request_response_multistream(c)
    test_cached_header_and_block_invalidation(c)
    test_negative_window_blocks_pending(c)
    test_continuation_and_split(c)
    test_sensitive_flags(c)
    test_flow_control(c)
    test_ping_rst_goaway(c)
    test_poll_partial(c)
    test_explicit_auto_and_hpack_sync(c)
    test_limits_and_errors(c)
    print(f"capi_driver_smoke: {CASES} checks PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
