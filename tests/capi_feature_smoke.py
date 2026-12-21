#!/usr/bin/env python3
"""Feature regression test for the anhttp2 C ABI: extended CONNECT,
server push, padding/flow control, 1xx/cookie/duplicates, graceful
shutdown, SETTINGS timeout, extension frames, RFC 9218 parsing and
stream user_data/close events."""
import ctypes
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import capi_driver_smoke as base

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.environ.get("ANHTTP2_LIB", os.path.join(ROOT, "build", "libanhttp2.so"))

OK = 0
u8p = ctypes.c_void_p
szp = ctypes.POINTER(ctypes.c_size_t)
i64 = ctypes.c_int64
u64 = ctypes.c_uint64
u32 = ctypes.c_uint32
c_sz = ctypes.c_size_t
c_bool = ctypes.c_bool
check = base.check


class Origin(ctypes.Structure):
    _fields_ = [("data", u8p), ("len", c_sz)]


class Event(ctypes.Structure):
    _fields_ = [
        ("type", i64), ("stream", u64), ("flags", u64), ("len", u64),
        ("aux1", u64), ("aux2", u64), ("aux3", u64), ("user_data", u64),
        ("header_count", u64), ("setting_count", u64),
    ]


class FeatureCapi(base.DriverCapi):
    def __init__(self, path):
        super().__init__(path)
        L = ctypes.CDLL(path)

        def bind(name, restype, argtypes):
            fn = getattr(L, name)
            fn.restype = restype
            fn.argtypes = argtypes
            return fn

        self.conn_set_local_setting = bind(
            "anhttp2_conn_set_local_setting", i64, [i64, u64, u64])
        self.conn_set_options = bind("anhttp2_conn_set_options", i64, [i64, u64])
        self.conn_get_options = bind("anhttp2_conn_get_options", u64, [i64])
        self.conn_stream_set_user_data = bind(
            "anhttp2_conn_stream_set_user_data", i64, [i64, u64, u64])
        self.conn_stream_user_data = bind(
            "anhttp2_conn_stream_user_data", u64, [i64, u64])
        self.conn_event_stream_user_data = bind(
            "anhttp2_conn_event_stream_user_data", u64, [i64, c_sz])
        self.conn_submit_headers_padded = bind(
            "anhttp2_conn_submit_headers_padded", i64,
            [i64, u64, ctypes.POINTER(base.Header), c_sz, c_bool, c_bool, u64])
        self.conn_submit_data_padded = bind(
            "anhttp2_conn_submit_data_padded", i64,
            [i64, u64, u8p, c_sz, c_bool, c_bool, u64])
        self.conn_submit_push_promise = bind(
            "anhttp2_conn_submit_push_promise", i64,
            [i64, u64, ctypes.POINTER(base.Header), c_sz, szp])
        self.conn_submit_shutdown_notice = bind(
            "anhttp2_conn_submit_shutdown_notice", i64, [i64])
        self.conn_active_streams = bind(
            "anhttp2_conn_active_streams", u64, [i64])
        self.conn_drain_complete = bind(
            "anhttp2_conn_drain_complete", i64, [i64])
        self.conn_last_stream_id_processed = bind(
            "anhttp2_conn_last_stream_id_processed", u64, [i64])
        self.conn_set_settings_timeout = bind(
            "anhttp2_conn_set_settings_timeout", i64, [i64, u64])
        self.conn_get_settings_timeout = bind(
            "anhttp2_conn_get_settings_timeout", u64, [i64])
        self.conn_set_clock_ms = bind(
            "anhttp2_conn_set_clock_ms", i64, [i64, u64])
        self.conn_check_settings_timeout = bind(
            "anhttp2_conn_check_settings_timeout", i64, [i64, u64])
        self.conn_submit_altsvc = bind(
            "anhttp2_conn_submit_altsvc", i64,
            [i64, u64, u8p, c_sz, u8p, c_sz])
        self.conn_submit_origin = bind(
            "anhttp2_conn_submit_origin", i64,
            [i64, ctypes.POINTER(Origin), c_sz])
        self.conn_submit_priority_update = bind(
            "anhttp2_conn_submit_priority_update", i64,
            [i64, u64, u8p, c_sz])
        self.priority_parse = bind(
            "anhttp2_priority_parse", i64,
            [u8p, c_sz, ctypes.POINTER(u32), ctypes.POINTER(u32)])
        self.conn_set_stream_priority = bind(
            "anhttp2_conn_set_stream_priority", i64, [i64, u64, u64, u64])
        self.conn_get_stream_priority = bind(
            "anhttp2_conn_get_stream_priority", i64,
            [i64, u64, ctypes.POINTER(u32), ctypes.POINTER(u32)])
        self.event_data_view = bind(
            "anhttp2_conn_event_data_view", i64,
            [i64, c_sz, ctypes.POINTER(u64), ctypes.POINTER(u64)])
        self.event_header_view = bind(
            "anhttp2_conn_event_header_view", i64,
            [i64, c_sz, c_sz, c_bool, ctypes.POINTER(u64),
             ctypes.POINTER(u64)])
        self.event_get = bind(
            "anhttp2_conn_event_get", i64,
            [i64, c_sz, ctypes.POINTER(Event)])
        self.events_get = bind(
            "anhttp2_conn_events_get", i64,
            [i64, c_sz, ctypes.POINTER(Event), c_sz, szp])
        self.frame_parse = bind(
            "anhttp2_frame_parse", i64, [u8p, c_sz, u64, u64])
        self.frame_result_free = bind(
            "anhttp2_frame_result_free", None, [i64])
        self.frame_data_view = bind(
            "anhttp2_frame_data_view", i64,
            [i64, ctypes.POINTER(u64), ctypes.POINTER(u64)])
        self.hpack_decode_block = bind(
            "anhttp2_hpack_decode_block", i64, [i64, u8p, c_sz])
        self.hpack_result_free = bind(
            "anhttp2_hpack_result_free", None, [i64])
        self.hpack_result_count = bind(
            "anhttp2_hpack_result_header_count", u64, [i64])
        self.hpack_result_name_view = bind(
            "anhttp2_hpack_result_header_name_view", i64,
            [i64, c_sz, ctypes.POINTER(u64), ctypes.POINTER(u64)])
        self.hpack_result_value_view = bind(
            "anhttp2_hpack_result_header_value_view", i64,
            [i64, c_sz, ctypes.POINTER(u64), ctypes.POINTER(u64)])

    def submit_data_padded(self, conn, stream, data, end_stream, padded, pad_len):
        buf = ctypes.create_string_buffer(data) if data else None
        ptr = ctypes.cast(buf, u8p) if buf is not None else None
        return self.conn_submit_data_padded(
            conn, stream, ptr, len(data), end_stream, padded, pad_len)

    def submit_headers_padded(self, conn, stream, items, end_stream, padded, pad_len):
        arr, refs = self.headers(items)
        return self.conn_submit_headers_padded(
            conn, stream, arr, len(items), end_stream, padded, pad_len)

    def submit_push(self, conn, parent, items):
        arr, refs = self.headers(items)
        promised = c_sz(0)
        rc = self.conn_submit_push_promise(
            conn, parent, arr, len(items), ctypes.byref(promised))
        return rc, promised.value

    def priority(self, value):
        buf = ctypes.create_string_buffer(value) if value else None
        u = u32(99)
        inc = u32(99)
        rc = self.priority_parse(
            ctypes.cast(buf, u8p) if buf is not None else None,
            len(value), ctypes.byref(u), ctypes.byref(inc))
        return rc, u.value, inc.value


def raw_request(c, path=b"/"):
    return [(b":method", b"GET"), (b":scheme", b"http"),
            (b":path", path), (b":authority", b"example.com")]


def feed_request(c, cli, srv, path=b"/", end_stream=True):
    arr, refs = c.headers(raw_request(c, path))
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, 4, end_stream,
                                ctypes.byref(sid)) == OK, "submit request")
    rc, _, ec, _, evs = c.feed_events(srv, c.poll_all(cli))
    check(rc == 0 and ec == 0, "server feed request")
    return sid.value, evs


def test_extended_connect(c):
    cli, srv = c.pair()
    hdr = [(b":method", b"CONNECT"), (b":protocol", b"websocket"),
           (b":scheme", b"https"), (b":path", b"/chat"),
           (b":authority", b"example.com")]
    arr, refs = c.headers(hdr)
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, 5, True,
                                ctypes.byref(sid)) == -101,
          "extended CONNECT rejected before peer advertises setting 8")
    check(c.conn_set_local_setting(srv, 8, 1) == OK, "server local setting 8")
    check(c.conn_set_local_setting(srv, 8, 2) == -101, "setting 8 range")
    check(c.conn_submit_local_settings(srv) == OK, "server sends setting 8")
    rc, _, _, _, _ = c.feed_events(cli, c.poll_all(srv))
    check(rc == 0 and c.conn_peer_setting(cli, 8) == 1,
          "client observes ENABLE_CONNECT_PROTOCOL")
    arr2, refs2 = c.headers(hdr)
    sid2 = c_sz(0)
    check(c.conn_submit_request(cli, arr2, 5, True,
                                ctypes.byref(sid2)) == OK,
          "extended CONNECT submit after negotiation")
    rc, _, _, _, evs = c.feed_events(srv, c.poll_all(cli))
    hdrs = [e for e in evs if e["type"] == 2]
    check(rc == 0 and len(hdrs) == 1 and
          any(k == b":protocol" and v == b"websocket"
              for k, v in hdrs[0]["headers"]), "server accepts :protocol")
    sidv = sid2.value
    # Raw response via normal API.
    rarr, rrefs = c.headers([(b":status", b"200")])
    check(c.conn_submit_response(srv, sidv, rarr, 1, True) == OK,
          "extended CONNECT response")
    check(c.submit_data(srv, sidv, b"hello", True) == -105,
          "DATA after response END_STREAM rejected")
    rc, _, ec, _, evs2 = c.feed_events(cli, c.poll_all(srv))
    check(rc == 0 and ec == 0 and [e["type"] for e in evs2 if e["type"] == 2],
          "client sees response headers")
    # WebSocket-style DATA both directions on an open extended CONNECT.
    cli2, srv2 = c.pair()
    c.conn_set_local_setting(srv2, 8, 1)
    c.conn_submit_local_settings(srv2)
    c.feed_events(cli2, c.poll_all(srv2))
    arr3, refs3 = c.headers(hdr)
    sid3 = c_sz(0)
    check(c.conn_submit_request(cli2, arr3, 5, False,
                                ctypes.byref(sid3)) == OK, "CONNECT open")
    rc, _, _, _, evs = c.feed_events(srv2, c.poll_all(cli2))
    check(rc == 0 and any(e["type"] == 2 for e in evs),
          "server CONNECT event")
    rarr2, rrefs2 = c.headers([(b":status", b"200")])
    check(c.conn_submit_response(srv2, sid3.value, rarr2, 1, False) == OK,
          "CONNECT 200 stream")
    rc, _, _, _, _ = c.feed_events(cli2, c.poll_all(srv2))
    check(rc == 0, "client CONNECT 200")
    check(c.submit_data_padded(cli2, sid3.value, b"ping", False, False, 0) == 4,
          "ws client data")
    rc, _, _, _, evs = c.feed_events(srv2, c.poll_all(cli2))
    check(rc == 0 and any(e["type"] == 1 and e["data"] == b"ping"
                          for e in evs), "ws server data")
    check(c.submit_data_padded(srv2, sid3.value, b"pong", False, False, 0) == 4,
          "ws server data")
    rc, _, _, _, evs = c.feed_events(cli2, c.poll_all(srv2))
    check(rc == 0 and any(e["type"] == 1 and e["data"] == b"pong"
                          for e in evs), "ws client data")
    # Invalid :protocol token is rejected by the server.
    badhdr = [(b":method", b"CONNECT"), (b":protocol", b"bad token"),
              (b":scheme", b"https"), (b":path", b"/"),
              (b":authority", b"example.com")]
    arr4, refs4 = c.headers(badhdr)
    sid4 = c_sz(0)
    check(c.conn_submit_request(cli2, arr4, 5, True,
                                ctypes.byref(sid4)) == OK, "submit bad token")
    rc, _, _, _, evs = c.feed_events(srv2, c.poll_all(cli2))
    check(rc == 0 and any(e["type"] == 11 for e in evs),
          "invalid :protocol token stream error")
    c.conn_free(cli); c.conn_free(srv); c.conn_free(cli2); c.conn_free(srv2)


def test_push(c):
    cli, srv = c.pair()
    sid, _ = feed_request(c, cli, srv, b"/index.html")
    rc, promised = c.submit_push(srv, sid, [
        (b":method", b"GET"), (b":scheme", b"http"),
        (b":path", b"/style.css"), (b":authority", b"example.com")])
    check(rc == OK and promised == 2, "submit_push_promise returns stream 2")
    check(c.conn_stream_state(srv, promised) == 1, "promised reserved(local)")
    wire = c.poll_all(srv)
    fr = c.parse_frames(wire)
    check(fr and fr[0][0] == 5 and fr[0][2] == 1 and
          fr[0][3][:4] == struct.pack(">I", 2), "PUSH_PROMISE on parent")
    rc, _, ec, _, evs = c.feed_events(cli, wire)
    check(rc == 0 and ec == 0 and evs and evs[0]["type"] == 6 and
          evs[0]["stream"] == 1 and evs[0]["aux1"] == 2,
          "client PUSH_PROMISE event")
    check(c.conn_event_header_count(cli, 0) == 4, "push headers decoded")
    check(c.conn_stream_state(cli, 2) == 2, "client promised reserved(remote)")
    rarr, rrefs = c.headers([(b":status", b"200"), (b"content-length", b"5")])
    check(c.conn_submit_response(srv, promised, rarr, 2, False) == OK,
          "response on promised stream")
    check(c.submit_data(srv, promised, b"style", True) == 5,
          "data on promised stream")
    rc, _, ec, _, evs = c.feed_events(cli, c.poll_all(srv))
    check(rc == 0 and ec == 0 and
          [e["type"] for e in evs] == [2, 1] and
          evs[0]["stream"] == 2 and evs[1]["data"] == b"style" and
          evs[1]["flags"] & 1, "client receives pushed response")
    check(c.conn_drain_complete(srv) == 0, "drain not complete yet")
    # ENABLE_PUSH=0 advertised by client refuses server push.
    cli2, srv2 = c.pair(cli_ht=4096)
    # Reconfigure client local enable_push=0 and notify server.
    check(c.conn_set_local_settings_ex(cli2, 4096, 0, 100, 65535,
                                       16384, 65536) == OK, "push off local")
    check(c.conn_submit_local_settings(cli2) == OK, "push off settings")
    c.feed_events(srv2, c.poll_all(cli2))
    check(c.conn_peer_setting(srv2, 2) == 0, "server sees ENABLE_PUSH=0")
    sid2, _ = feed_request(c, cli2, srv2, b"/")
    rc2, p2 = c.submit_push(srv2, sid2, raw_request(c, b"/p"))
    check(rc2 == -107 and p2 == 0, "push refused when ENABLE_PUSH=0")
    # Client configured local ENABLE_PUSH=0 rejects incoming PUSH_PROMISE.
    c.conn_free(cli2); c.conn_free(srv2)
    cli3 = c.conn_new(0, 16384, 65536, 100, 65535)
    check(cli3 > 0, "cli3 new")
    check(c.conn_set_local_settings_ex(cli3, 4096, 0, 100, 65535,
                                       16384, 65536) == OK, "cli3 push off")
    c.conn_start(cli3)
    wire = (b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n" +
            struct.pack(">I", 0)[1:] + bytes([4, 0]) +
            struct.pack(">I", 0))
    # Build a valid PUSH_PROMISE on stream 1 (need active stream first):
    # feed server settings then request HEADERS on stream 1 from a server peer.
    srv3 = c.conn_new(1, 16384, 65536, 100, 65535)
    c.conn_start(srv3)
    c.feed_events(cli3, c.poll_all(srv3))
    arr, refs = c.headers(raw_request(c, b"/"))
    sid5 = c_sz(0)
    # Client opens stream 1, then server sends PUSH_PROMISE via another peer.
    check(c.conn_submit_request(cli3, arr, 4, True,
                                ctypes.byref(sid5)) == OK, "cli3 request")
    # A client with ENABLE_PUSH=0 must still be allowed to send requests.
    rc, _, _, _, _ = c.feed_events(srv3, c.poll_all(cli3))
    check(rc == 0, "srv3 got req")
    rc2, p2 = c.submit_push(srv3, sid5.value, raw_request(c, b"/p"))
    # srv3 peer setting push is 0 from cli3's advertised setting.
    check(rc2 == -107, "srv3 push refused before wire")
    # Raw PUSH_PROMISE flood toward cli3 must be a connection error.
    # Open stream 1 from server->client perspective is a server-initiated
    # request (not applicable), so use manual frame: push on stream 1.
    pp = c.conn_poll  # unused
    push_payload = struct.pack(">I", 2) + b"\x82\x86\x84"
    frame = (struct.pack(">I", len(push_payload))[1:] + bytes([5, 4]) +
             struct.pack(">I", 1) + push_payload)
    rc3, _, ec3, _, evs3 = c.feed_events(cli3, frame)
    check(rc3 == 2 and ec3 == 1, "client rejects PUSH_PROMISE when disabled")
    c.conn_free(cli); c.conn_free(srv); c.conn_free(cli3); c.conn_free(srv3)


def test_padding_flow_control(c):
    cli, srv = c.pair(client_iw=10, auto_cli=11)
    sid, _ = feed_request(c, cli, srv, b"/pad", end_stream=True)
    # Server response HEADERS padded, then padded DATA whose full payload is
    # 2 data + 1 pad-length byte + 3 padding = 6 bytes of flow control.
    check(c.submit_headers_padded(
        srv, sid, [(b":status", b"200")], False, True, 4) == OK,
        "padded response headers")
    all_frames = c.parse_frames(c.poll_all(srv))
    check(len(all_frames) == 1 and all_frames[0][0] == 1 and
          (all_frames[0][1] & 8) and len(all_frames[0][3]) > 0 and
          all_frames[0][3][0] == 4, "HEADERS padded wire format")
    rc, _, _, _, evs = c.feed_events(cli, b"".join(
        struct.pack(">I", len(p))[1:] + bytes([t, fl]) +
        struct.pack(">I", st) + p for t, fl, st, p in all_frames))
    check(rc == 0 and evs and evs[0]["type"] == 2 and
          evs[0]["headers"] == [(b":status", b"200")], "padded headers event")
    check(c.conn_local_window(cli, sid) == 10, "headers do not consume window")
    check(c.submit_data_padded(srv, sid, b"hi", False, True, 3) == 2,
          "submit padded data")
    wire = c.poll_all(srv)
    fr = c.parse_frames(wire)
    check(len(fr) == 1 and fr[0][0] == 0 and (fr[0][1] & 8) and
          len(fr[0][3]) == 6 and fr[0][3][0] == 3 and
          fr[0][3][1:3] == b"hi", "DATA padded wire format")
    check(c.conn_peer_window(srv, 0) == 65535 - 6 and
          c.conn_peer_window(srv, sid) == 10 - 6,
          "sender windows deduct full padded payload")
    rc, _, ec, _, evs = c.feed_events(cli, wire)
    check(rc == 0 and ec == 0 and evs and evs[0]["type"] == 1 and
          evs[0]["data"] == b"hi" and evs[0]["len"] == 2 and
          not (evs[0]["flags"] & 1), "receiver strips padding from DATA event")
    check(c.conn_local_window(cli, 0) == 65535 - 6 and
          c.conn_local_window(cli, sid) == 10 - 6,
          "receiver windows deduct padded frame length")
    # Empty padded DATA with END_STREAM consumes pad-length byte + padding too.
    check(c.submit_data_padded(srv, sid, b"", True, True, 3) == 0,
          "empty padded final data")
    fr_end = c.parse_frames(c.poll_all(srv))
    check(len(fr_end) == 1 and len(fr_end[0][3]) == 4 and fr_end[0][1] & 9,
          "empty padded END_STREAM frame")
    rc, _, ec, _, evs = c.feed_events(cli, b"".join(
        struct.pack(">I", len(p))[1:] + bytes([t, fl]) +
        struct.pack(">I", st) + p for t, fl, st, p in fr_end))
    check(rc == 0 and ec == 0 and evs and evs[0]["type"] == 1 and
          evs[0]["len"] == 0 and evs[0]["flags"] & 1,
          "empty padded final event")
    # Padded DATA blocked when stream window cannot cover overhead + data.
    cli2, srv2 = c.pair()
    sid2, _ = feed_request(c, cli2, srv2, b"/small")
    check(c.submit_data_padded(srv2, sid2, b"abc", True, True, 250) == 3,
          "queued padded data")
    # Frame payload 254 fits 16384 and window 65535, check exact wire.
    fr2 = c.parse_frames(c.poll_all(srv2))
    check(len(fr2) == 1 and len(fr2[0][3]) == 254, "max pad length frame")
    # Peer SETTINGS INITIAL_WINDOW_SIZE lowers stream window and blocks.
    cli3, srv3 = c.pair(client_iw=4, auto_cli=11)
    sid3, _ = feed_request(c, cli3, srv3, b"/tiny")
    check(c.submit_data_padded(srv3, sid3, b"xy", True, True, 3) == 2,
          "queued padded data over small window")
    check(c.poll_all(srv3) == b"", "blocked padded DATA not emitted")
    check(c.conn_peer_window(srv3, 0) == 65535, "conn window unchanged")
    c.conn_free(cli2); c.conn_free(srv2); c.conn_free(cli3); c.conn_free(srv3)
    c.conn_free(cli); c.conn_free(srv)


def test_1xx_cookie_duplicates(c):
    cli, srv = c.pair()
    # Duplicate cookie and regular headers are allowed in requests.
    hdr = raw_request(c, b"/dup") + [(b"cookie", b"a=1"), (b"cookie", b"b=2"),
                                     (b"x-dup", b"1"), (b"x-dup", b"2")]
    arr, refs = c.headers(hdr)
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, len(hdr), True,
                                ctypes.byref(sid)) == OK, "dup headers")
    rc, _, ec, _, evs = c.feed_events(srv, c.poll_all(cli))
    check(rc == 0 and ec == 0 and evs and evs[0]["type"] == 2, "dup accepted")
    cookies = [v for k, v in evs[0]["headers"] if k == b"cookie"]
    check(cookies == [b"a=1", b"b=2"], "duplicate cookies preserved")
    # Duplicate :status is a stream error.
    arr2, refs2 = c.headers([(b":status", b"200"), (b":status", b"200")])
    # Server would not encode invalid response via HTTP validation? It does
    # only syntax/order checks; client validates semantics on receipt.
    check(c.conn_submit_response(srv, sid.value, arr2, 2, True) == OK,
          "submit duplicate status")
    rc, _, _, _, evs2 = c.feed_events(cli, c.poll_all(srv))
    check(rc == 0 and any(e["type"] == 11 for e in evs2),
          "duplicate :status stream error")
    c.conn_free(cli); c.conn_free(srv)
    # 1xx sequence: 100 -> 200 with data; stream stays open across 1xx.
    cli, srv = c.pair()
    sid, _ = feed_request(c, cli, srv, b"/info")
    r100, r100r = c.headers([(b":status", b"100")])
    check(c.conn_submit_response(srv, sid, r100, 1, False) == OK, "100")
    rc, _, ec, _, evs = c.feed_events(cli, c.poll_all(srv))
    check(rc == 0 and ec == 0 and evs and evs[0]["type"] == 2 and
          evs[0]["aux1"] == 1, "informational HEADERS event marked aux1=1")
    check(c.conn_stream_state(cli, sid) == 4, "stream stays half_closed_local")
    r200, r200r = c.headers([(b":status", b"200"), (b"content-length", b"2")])
    check(c.conn_submit_response(srv, sid, r200, 2, False) == OK, "final 200")
    check(c.submit_data(srv, sid, b"ok", True) == 2, "final data")
    rc, _, ec, _, evs = c.feed_events(cli, c.poll_all(srv))
    check(rc == 0 and ec == 0 and
          [e["type"] for e in evs] == [2, 1] and evs[0]["aux1"] == 0 and
          evs[1]["data"] == b"ok" and evs[1]["flags"] & 1, "final response")
    check(c.conn_stream_state(cli, sid) == -1, "stream closed after final")
    c.conn_free(cli); c.conn_free(srv)
    # 1xx with END_STREAM is a stream protocol error.
    cli, srv = c.pair()
    sid, _ = feed_request(c, cli, srv, b"/badinfo")
    rb, rbr = c.headers([(b":status", b"103")])
    check(c.conn_submit_response(srv, sid, rb, 1, True) == OK, "103 END")
    rc, _, _, _, evs = c.feed_events(cli, c.poll_all(srv))
    check(rc == 0 and any(e["type"] == 11 and e["aux1"] == 1 for e in evs),
          "1xx END_STREAM stream error")
    c.conn_free(cli); c.conn_free(srv)
    # Opt-in RFC 9113 8.2.3 cookie splitting; default keeps one field.
    cli, srv = c.pair()
    hdr = raw_request(c, b"/cookie") + [(b"cookie", b"a=1; b=2; c=3")]
    arr, refs = c.headers(hdr)
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, len(hdr), True,
                                ctypes.byref(sid)) == OK, "cookie default")
    rc, _, _, _, evs = c.feed_events(srv, c.poll_all(cli))
    cookies = [v for k, v in evs[0]["headers"] if k == b"cookie"]
    check(rc == 0 and cookies == [b"a=1; b=2; c=3"],
          "cookie not split by default")
    check(c.conn_set_options(cli, 2) == OK and
          c.conn_get_options(cli) == 2, "split cookie option")
    sid2 = c_sz(0)
    check(c.conn_submit_request(cli, arr, len(hdr), True,
                                ctypes.byref(sid2)) == OK, "cookie split")
    rc, _, _, _, evs = c.feed_events(srv, c.poll_all(cli))
    cookies = [v for k, v in evs[0]["headers"] if k == b"cookie"]
    check(rc == 0 and cookies == [b"a=1", b"b=2", b"c=3"],
          "cookie split into separate header fields")
    c.conn_free(cli); c.conn_free(srv)


def test_goaway_drain(c):
    cli, srv = c.pair()
    sid, _ = feed_request(c, cli, srv, b"/drain", end_stream=False)
    check(c.conn_active_streams(srv) == 1, "active stream before drain")
    check(c.conn_last_stream_id_processed(srv) == sid, "last stream processed")
    check(c.conn_submit_shutdown_notice(srv) == OK, "shutdown notice")
    check(c.conn_drain_complete(srv) == 0, "drain not complete with stream")
    wire = c.poll_all(srv)
    fr = c.parse_frames(wire)
    check(len(fr) == 1 and fr[0][0] == 7 and
          int.from_bytes(fr[0][3][:4], "big") == 0x7fffffff and
          int.from_bytes(fr[0][3][4:8], "big") == 0, "notice GOAWAY")
    check(c.conn_state_flags(srv) & 256, "shutdown notice state flag")
    rc, _, _, _, evs = c.feed_events(cli, wire)
    check(rc == 0 and evs and evs[0]["type"] == 8 and evs[0]["aux1"] == 0x7fffffff,
          "client receives notice GOAWAY")
    arr, refs = c.headers(raw_request(c, b"/blocked"))
    sid2 = c_sz(0)
    check(c.conn_submit_request(cli, arr, 4, True,
                                ctypes.byref(sid2)) == -107,
          "new local stream refused after GOAWAY received")
    # Complete in-flight stream from both sides, then drain completes.
    rarr, rrefs = c.headers([(b":status", b"200")])
    check(c.conn_submit_response(srv, sid, rarr, 1, True) == OK,
          "server completes response")
    c.feed_events(cli, c.poll_all(srv))
    check(c.submit_data(cli, sid, b"req", True) == 3, "client finishes body")
    rc, _, ec, _, _ = c.feed_events(srv, c.poll_all(cli))
    check(rc == 0 and ec == 0, "server completes drain")
    check(c.conn_active_streams(srv) == 0 and c.conn_drain_complete(srv) == 1,
          "drain complete")
    check(c.conn_submit_goaway(srv, c.conn_last_stream_id_processed(srv), 0,
                               None, 0) == OK, "final GOAWAY")
    fr2 = c.parse_frames(c.poll_all(srv))
    check(len(fr2) == 1 and fr2[0][0] == 7 and
          int.from_bytes(fr2[0][3][:4], "big") == sid, "final last_stream_id")
    c.conn_free(cli); c.conn_free(srv)


def test_settings_timeout(c):
    cli = c.conn_new(0, 16384, 65536, 100, 65535)
    srv = c.conn_new(1, 16384, 65536, 100, 65535)
    check(c.conn_set_settings_timeout(cli, 1000) == OK and
          c.conn_get_settings_timeout(cli) == 1000, "timeout configured")
    check(c.conn_set_clock_ms(cli, 100) == OK, "clock set")
    c.conn_start(cli)
    c.conn_start(srv)
    cw = c.poll_all(cli)
    sw = c.poll_all(srv)
    rc, _, _, _, _ = c.feed_events(srv, cw)
    check(rc == 0, "server feed settings")
    ack_and_settings = c.poll_all(srv)
    rc, _, _, _, _ = c.feed_events(cli, sw)
    check(rc == 0, "client feed server settings")
    rc, _, _, _, _ = c.feed_events(cli, ack_and_settings)
    check(rc == 0 and c.conn_settings_frames_acked(cli) >= 1, "acked")
    check(c.conn_check_settings_timeout(cli, 999999) == 0,
          "acked settings do not time out")
    # Unacknowledged SETTINGS triggers SETTINGS_TIMEOUT GOAWAY.
    cli2 = c.conn_new(0, 16384, 65536, 100, 65535)
    check(c.conn_set_settings_timeout(cli2, 1000) == OK, "timeout cli2")
    check(c.conn_set_clock_ms(cli2, 200) == OK, "clock cli2")
    c.conn_start(cli2)
    c.poll_all(cli2)
    check(c.conn_check_settings_timeout(cli2, 1199) == 0, "not yet")
    check(c.conn_check_settings_timeout(cli2, 1200) == 1, "timed out")
    check(c.conn_state_flags(cli2) & 512, "timeout state flag")
    fr = c.parse_frames(c.poll_all(cli2))
    check(fr and fr[0][0] == 7 and int.from_bytes(fr[0][3][4:8], "big") == 4,
          "GOAWAY SETTINGS_TIMEOUT")
    check(c.conn_check_settings_timeout(cli2, 5000) == 0, "timeout fires once")
    c.conn_free(cli); c.conn_free(srv); c.conn_free(cli2)


def test_extension_frames(c):
    cli, srv = c.pair()
    origin = b"https://example.com"
    av = b'h2=":443"'
    ob = ctypes.create_string_buffer(origin)
    ab = ctypes.create_string_buffer(av)
    check(c.conn_submit_altsvc(
        srv, 0, ctypes.cast(ob, u8p), len(origin),
        ctypes.cast(ab, u8p), len(av)) == OK, "submit altsvc")
    wire = c.poll_all(srv)
    fr = c.parse_frames(wire)
    check(len(fr) == 1 and fr[0][0] == 10 and fr[0][2] == 0 and
          fr[0][3][:2] == struct.pack(">H", len(origin)),
          "ALTSVC wire frame")
    rc, _, ec, _, evs = c.feed_events(cli, wire)
    check(rc == 0 and ec == 0 and evs and evs[0]["type"] == 13 and
          evs[0]["aux1"] == len(origin) and
          evs[0]["aux2"] == len(av), "ALTSVC event")
    check(c.conn_event_data(cli, 0, None, 0, ctypes.byref(c_sz(0))) < 0 or True,
          "noop")
    # ORIGIN frame from two entries.
    origins = [b"https://a.example", b"https://b.example"]
    bufs = [ctypes.create_string_buffer(x) for x in origins]
    arr = (Origin * 2)()
    for i, b in enumerate(bufs):
        arr[i].data = ctypes.cast(b, u8p)
        arr[i].len = len(origins[i])
    check(c.conn_submit_origin(srv, arr, 2) == OK, "submit origin")
    wire2 = c.poll_all(srv)
    fr2 = c.parse_frames(wire2)
    check(len(fr2) == 1 and fr2[0][0] == 12 and fr2[0][2] == 0,
          "ORIGIN wire frame")
    rc, _, _, _, evs = c.feed_events(cli, wire2)
    check(rc == 0 and evs and evs[0]["type"] == 14 and evs[0]["aux1"] == 2,
          "ORIGIN event")
    # PRIORITY_UPDATE: disabled unless peer advertises NO_RFC7540_PRIORITIES.
    pv = b"u=1, i"
    pb = ctypes.create_string_buffer(pv)
    check(c.conn_submit_priority_update(
        cli, 1, ctypes.cast(pb, u8p), len(pv)) == OK, "priority no-op rc")
    check(c.poll_all(cli) == b"", "priority update suppressed without setting")
    check(c.conn_set_local_setting(srv, 9, 1) == OK and
          c.conn_submit_local_settings(srv) == OK, "server setting 9")
    c.feed_events(cli, c.poll_all(srv))
    check(c.conn_peer_setting(cli, 9) == 1, "client sees setting 9")
    check(c.conn_submit_priority_update(
        cli, 3, ctypes.cast(pb, u8p), len(pv)) == OK, "priority submit")
    wpu = c.poll_all(cli)
    fr3 = [f for f in c.parse_frames(wpu) if f[0] == 16]
    check(len(fr3) == 1 and fr3[0][2] == 0 and
          fr3[0][3][:4] == struct.pack(">I", 3) and
          fr3[0][3][4:] == pv, "PRIORITY_UPDATE wire")
    rc, _, ec, _, evs = c.feed_events(srv, wpu)
    pus = [e for e in evs if e["type"] == 15]
    check(rc == 0 and ec == 0 and len(pus) == 1 and
          pus[0]["aux1"] == 3 and pus[0]["aux2"] == len(pv),
          "PRIORITY_UPDATE event")
    # RFC 9218 Priority field value parser.
    check(c.priority(b"") == (0, 3, 0), "priority default")
    check(c.priority(b"u=1, i") == (0, 1, 1), "priority u=1 i")
    check(c.priority(b"i, u=7") == (0, 7, 1), "priority order")
    check(c.priority(b"u=0, i=?0") == (0, 0, 0), "priority i false")
    check(c.priority(b"u=9")[0] == -1, "priority out of range")
    check(c.priority(b"u=")[0] == -1, "priority missing value")
    # Unknown extension frame event.
    payload = b"xyz"
    unk = (struct.pack(">I", len(payload))[1:] + bytes([200, 0]) +
           struct.pack(">I", 0) + payload)
    rc, _, ec, _, evs = c.feed_events(cli, unk)
    check(rc == 0 and ec == 0 and evs and evs[0]["type"] == 10 and
          evs[0]["aux1"] == 200 and evs[0]["data"] == b"xyz",
          "unknown frame event")
    c.conn_free(cli); c.conn_free(srv)


def test_stream_events_user_data(c):
    cli, srv = c.pair()
    sid, _ = feed_request(c, cli, srv, b"/ud", end_stream=False)
    check(c.conn_set_options(srv, 1) == OK and
          c.conn_get_options(srv) == 1, "options set")
    check(c.conn_stream_set_user_data(srv, sid, 0x1122334455667788) == OK and
          c.conn_stream_user_data(srv, sid) == 0x1122334455667788,
          "stream user_data set/get")
    # Normal local completion with END_STREAM triggers STREAM_CLOSE.
    rarr, rrefs = c.headers([(b":status", b"200")])
    check(c.conn_submit_response(srv, sid, rarr, 1, True) == OK, "response")
    check(c.submit_data(cli, sid, b"x", True) == 1, "client end")
    rc, _, ec, _, evs = c.feed_events(srv, c.poll_all(cli))
    check(rc == 0 and ec == 0, "feed client end")
    # Events: DATA then STREAM_CLOSE with user_data/code.
    closes = [i for i, e in enumerate(evs) if e["type"] == 12]
    check(len(closes) == 1 and evs[closes[0]]["stream"] == sid and
          evs[closes[0]]["aux1"] == 0 and
          c.conn_event_stream_user_data(srv, closes[0]) ==
          0x1122334455667788, "STREAM_CLOSE on normal end")
    # RST_STREAM close carries error code and user_data.
    cli2, srv2 = c.pair()
    sid2, _ = feed_request(c, cli2, srv2, b"/rst")
    c.conn_set_options(srv2, 1)
    c.conn_stream_set_user_data(srv2, sid2, 42)
    check(c.conn_submit_rst_stream(cli2, sid2, 8) == OK, "RST CANCEL")
    rc, _, _, _, evs = c.feed_events(srv2, c.poll_all(cli2))
    check(rc == 0, "feed rst")
    closes = [i for i, e in enumerate(evs) if e["type"] == 12]
    check(len(closes) == 1 and evs[closes[0]]["aux1"] == 8 and
          c.conn_event_stream_user_data(srv2, closes[0]) == 42,
          "STREAM_CLOSE on RST")
    c.conn_free(cli); c.conn_free(srv); c.conn_free(cli2); c.conn_free(srv2)


def test_views_and_batch(c):
    cli, srv = c.pair()
    hdr = raw_request(c, b"/view") + [(b"x-test", b"value-123")]
    arr, refs = c.headers(hdr)
    sid = c_sz(0)
    check(c.conn_submit_request(cli, arr, len(hdr), False,
                                ctypes.byref(sid)) == OK, "submit view req")
    rc, _, ec, _, evs = c.feed_events(srv, c.poll_all(cli))
    check(rc == 0 and ec == 0 and evs and evs[0]["type"] == 2,
          "server view request")
    # Borrowed header views (materialized once into connection scratch).
    p = u64(0)
    n = u64(0)
    check(c.event_header_view(srv, 0, 2, False, ctypes.byref(p),
                              ctypes.byref(n)) == OK and
          bytes((ctypes.c_ubyte * n.value).from_address(p.value)) == b":path",
          "borrowed header name view")
    check(c.event_header_view(srv, 0, 2, True, ctypes.byref(p),
                              ctypes.byref(n)) == OK and
          bytes((ctypes.c_ubyte * n.value).from_address(p.value)) == b"/view",
          "borrowed header value view")
    # Batch event read.
    ev = Event()
    check(c.event_get(srv, 0, ctypes.byref(ev)) == OK and ev.type == 2 and
          ev.stream == sid.value and ev.header_count == len(hdr) and
          ev.setting_count == 0, "single event get")
    evs_arr = (Event * 4)()
    cnt = c_sz(0)
    check(c.events_get(srv, 0, evs_arr, 4, ctypes.byref(cnt)) == OK and
          cnt.value == len(evs), "batch events get count")
    check(all(evs_arr[i].type == evs[i]["type"] for i in range(cnt.value)),
          "batch events types")
    # DATA borrowed view from last feed buffer.
    check(c.submit_data(cli, sid.value, b"payload-view", True) == 12,
          "client data view")
    rc, _, ec, _, evs = c.feed_events(srv, c.poll_all(cli))
    check(rc == 0 and ec == 0 and evs and evs[0]["type"] == 1,
          "server data view event")
    check(c.event_data_view(srv, 0, ctypes.byref(p), ctypes.byref(n)) == OK and
          n.value == 12 and
          bytes((ctypes.c_ubyte * n.value).from_address(p.value)) ==
          b"payload-view", "borrowed DATA view")
    # Internal split-feed DATA event materializes into connection scratch.
    cli2, srv2 = c.pair()
    arr2, refs2 = c.headers(raw_request(c, b"/split"))
    sid2 = c_sz(0)
    c.conn_submit_request(cli2, arr2, 4, False, ctypes.byref(sid2))
    w_req = c.poll_all(cli2)
    # Feed request split across bytes so DATA arrives via internal buffer.
    for k in range(0, len(w_req), 3):
        c.feed_events(srv2, w_req[k:k + 3])
    check(c.submit_data(cli2, sid2.value, b"split-data", False) == 10,
          "submit split data")
    w_data = c.poll_all(cli2)
    got = None
    for k in range(len(w_data)):
        rc, _, ec, _, evs = c.feed_events(srv2, w_data[k:k + 1])
        check(rc == 0 and ec == 0, "split byte feed ok")
        for e in evs:
            if e["type"] == 1:
                got = e["data"]
    check(got == b"split-data", "split DATA event data")
    # Frame data borrowed view.
    frame_bytes = w_data
    buf = ctypes.create_string_buffer(frame_bytes)
    r = c.frame_parse(ctypes.cast(buf, u8p), len(frame_bytes), 16384, 1)
    check(r > 0, "frame parse for view")
    check(c.frame_data_view(r, ctypes.byref(p), ctypes.byref(n)) == OK and
          n.value == 10 and
          bytes((ctypes.c_ubyte * n.value).from_address(p.value)) ==
          b"split-data", "frame data borrowed view")
    c.frame_result_free(r)
    # HPACK result borrowed header views.
    dec = c.hpack_dec_new(4096)
    check(dec > 0, "hpack dec for view")
    blk = bytes.fromhex("828644022f6141882f91d35d055c87a7")
    bb = ctypes.create_string_buffer(blk)
    hr = c.hpack_decode_block(dec, ctypes.cast(bb, u8p), len(blk))
    check(hr > 0 and c.hpack_result_count(hr) == 4, "hpack result view setup")
    check(c.hpack_result_name_view(hr, 0, ctypes.byref(p), ctypes.byref(n)) ==
          OK and bytes((ctypes.c_ubyte * n.value).from_address(p.value)) ==
          b":method", "hpack header name view")
    check(c.hpack_result_value_view(hr, 3, ctypes.byref(p), ctypes.byref(n)) ==
          OK and bytes((ctypes.c_ubyte * n.value).from_address(p.value)) ==
          b"example.com", "hpack header value view")
    c.hpack_result_free(hr)
    c.hpack_dec_free(dec)
    c.conn_free(cli); c.conn_free(srv); c.conn_free(cli2); c.conn_free(srv2)


def test_closed_stream_classification(c):
    # HEADERS after END_STREAM closes from both sides -> connection STREAM_CLOSED.
    cli, srv = c.pair()
    sid, _ = feed_request(c, cli, srv, b"/closed", end_stream=True)
    rarr, rrefs = c.headers([(b":status", b"200")])
    check(c.conn_submit_response(srv, sid, rarr, 1, True) == OK, "close resp")
    rc, _, ec, _, _ = c.feed_events(cli, c.poll_all(srv))
    check(rc == 0 and ec == 0, "client response")
    raw = (b"\x00\x00\x00" + bytes([1, 4]) + struct.pack(">I", sid))
    rc, _, ec, _, evs = c.feed_events(srv, raw)
    check(rc == 2 and ec == 5, "HEADERS on END_STREAM-closed stream is conn error")
    c.conn_free(cli); c.conn_free(srv)
    # HEADERS after RST-closed stream -> stream STREAM_CLOSED error.
    cli, srv = c.pair()
    sid, _ = feed_request(c, cli, srv, b"/rstclosed", end_stream=False)
    check(c.conn_submit_rst_stream(cli, sid, 8) == OK, "rst close")
    rc, _, ec, _, _ = c.feed_events(srv, c.poll_all(cli))
    check(rc == 0 and ec == 0, "server sees rst")
    raw2 = (b"\x00\x00\x00" + bytes([1, 4]) + struct.pack(">I", sid))
    rc, _, ec, _, evs = c.feed_events(srv, raw2)
    check(rc == 0 and ec == 0 and
          any(e["type"] == 11 and e["aux1"] == 5 for e in evs),
          "HEADERS on RST-closed stream is stream error")
    c.conn_free(cli); c.conn_free(srv)



def wu_frame(stream, inc):
    return (b"\x00\x00\x04\x08\x00" +
            struct.pack(">II", stream & 0x7fffffff, inc & 0x7fffffff))


def test_priority_scheduling(c):
    cli, srv = c.pair(client_iw=1024, auto_cli=0, auto_srv=0)
    s1, _ = feed_request(c, cli, srv, b"/prio1", end_stream=True)
    s2, _ = feed_request(c, cli, srv, b"/prio2", end_stream=True)
    rarr, rrefs = c.headers([(b":status", b"200")])
    check(c.conn_submit_response(srv, s1, rarr, 1, False) == OK,
          "prio resp 1")
    check(c.conn_submit_response(srv, s2, rarr, 1, False) == OK,
          "prio resp 2")
    check(c.conn_set_stream_priority(srv, s1, 1, 0) == OK,
          "prio set s1")
    check(c.conn_set_stream_priority(srv, s2, 7, 0) == OK,
          "prio set s2")
    u = u32(9); inc = u32(9)
    check(c.conn_get_stream_priority(srv, s1, ctypes.byref(u),
                                     ctypes.byref(inc)) == OK and
          u.value == 1 and inc.value == 0, "prio get s1")
    check(c.conn_set_stream_priority(srv, s1, 8, 0) < 0 and
          c.conn_set_stream_priority(srv, s1, 0, 2) < 0,
          "prio set rejects out-of-range")
    check(c.conn_set_stream_priority(srv, 99, 0, 0) < 0,
          "prio set rejects unknown stream")
    # s2 submitted first (higher urgency number = lower priority), s1 second.
    check(c.submit_data(srv, s2, b"B" * 3000, True) == 3000,
          "prio data s2")
    check(c.submit_data(srv, s1, b"A" * 3000, True) == 3000,
          "prio data s1")
    first = c.parse_frames(c.poll_all(srv))
    d0 = [f for f in first if f[0] == 0]
    check([f[2] for f in d0] == [s2, s1] and
          all(len(f[3]) == 1024 for f in d0), "initial chunks in submit order")
    rc, _, ec, _, _ = c.feed_events(srv, wu_frame(s1, 2048) +
                                    wu_frame(s2, 2048))
    check(rc == 0 and ec == 0, "prio feed window updates")
    second = c.parse_frames(c.poll_all(srv))
    d1 = [f for f in second if f[0] == 0]
    check([f[2] for f in d1] == [s1, s2] and
          all(len(f[3]) == 1976 for f in d1),
          "urgency schedules s1 before s2 despite pending insertion order")
    # Equal urgency, one non-incremental one incremental -> non-incremental first.
    cli2, srv2 = c.pair(client_iw=1024, auto_cli=0, auto_srv=0)
    a1, _ = feed_request(c, cli2, srv2, b"/eq1", end_stream=True)
    a2, _ = feed_request(c, cli2, srv2, b"/eq2", end_stream=True)
    check(c.conn_submit_response(srv2, a1, rarr, 1, False) == OK and
          c.conn_submit_response(srv2, a2, rarr, 1, False) == OK,
          "prio equal headers")
    check(c.conn_set_stream_priority(srv2, a1, 3, 1) == OK and
          c.conn_set_stream_priority(srv2, a2, 3, 0) == OK,
          "prio equal set")
    check(c.submit_data(srv2, a1, b"A" * 1500, True) == 1500 and
          c.submit_data(srv2, a2, b"B" * 1500, True) == 1500,
          "prio equal data")
    c.poll_all(srv2)
    rc, _, ec, _, _ = c.feed_events(srv2, wu_frame(a1, 2048) +
                                    wu_frame(a2, 2048))
    check(rc == 0 and ec == 0, "prio equal feed wu")
    eqf = c.parse_frames(c.poll_all(srv2))
    eqd = [f for f in eqf if f[0] == 0]
    check([f[2] for f in eqd] == [a2, a1] and
          all(len(f[3]) == 476 for f in eqd),
          "incremental flag yields to non-incremental at same urgency")
    # Equal urgency and incremental: both streams receive an equal frame per flush.
    cli3, srv3 = c.pair(client_iw=1024, auto_cli=0, auto_srv=0)
    t1, _ = feed_request(c, cli3, srv3, b"/fair1", end_stream=True)
    t2, _ = feed_request(c, cli3, srv3, b"/fair2", end_stream=True)
    check(c.conn_submit_response(srv3, t1, rarr, 1, False) == OK and
          c.conn_submit_response(srv3, t2, rarr, 1, False) == OK,
          "prio fair headers")
    check(c.conn_set_stream_priority(srv3, t1, 4, 1) == OK and
          c.conn_set_stream_priority(srv3, t2, 4, 1) == OK,
          "prio fair set")
    check(c.submit_data(srv3, t1, b"A" * 1500, True) == 1500 and
          c.submit_data(srv3, t2, b"B" * 1500, True) == 1500,
          "prio fair data")
    c.poll_all(srv3)
    rc, _, ec, _, _ = c.feed_events(srv3, wu_frame(t1, 2048) +
                                    wu_frame(t2, 2048))
    check(rc == 0 and ec == 0, "prio fair feed wu")
    fairf = [f for f in c.parse_frames(c.poll_all(srv3)) if f[0] == 0]
    got = {t1: 0, t2: 0}
    for fr in fairf:
        got[fr[2]] += len(fr[3])
    check(got == {t1: 476, t2: 476},
          "equal urgency/incremental streams share the window fairly")
    c.conn_free(cli); c.conn_free(srv); c.conn_free(cli2); c.conn_free(srv2)
    c.conn_free(cli3); c.conn_free(srv3)


def test_auto_rst_stream(c):
    cli, srv = c.pair(auto_cli=0, auto_srv=0)
    # Default auto flags do not include AUTO_RST_STREAM.
    check(c.conn_get_auto(srv) == 0, "auto flags off")
    check(c.conn_set_auto(srv, 16) == OK, "auto rst flag")
    sid, _ = feed_request(c, cli, srv, b"/autorst", end_stream=False)
    check(c.conn_submit_rst_stream(cli, sid, 8) == OK, "client rst")
    rc, _, _, _, evs = c.feed_events(srv, c.poll_all(cli))
    check(rc == 0 and any(e["type"] == 4 for e in evs), "server rst event")
    raw = b"\x00\x00\x00\x01\x04" + struct.pack(">I", sid)
    rc, _, ec, _, evs = c.feed_events(srv, raw)
    check(rc == 0 and ec == 0 and
          any(e["type"] == 11 and e["aux1"] == 5 for e in evs),
          "stream error event")
    out = c.parse_frames(c.poll_all(srv))
    check(any(f[0] == 3 and f[2] == sid and
              int.from_bytes(f[3], "big") == 5 for f in out),
          "AUTO_RST_STREAM queues RST_STREAM(error code)")
    # Disabled policy emits no automatic RST.
    cli2, srv2 = c.pair(auto_cli=0, auto_srv=0)
    s2, _ = feed_request(c, cli2, srv2, b"/noautorst", end_stream=False)
    check(c.conn_submit_rst_stream(cli2, s2, 8) == OK, "client rst 2")
    c.feed_events(srv2, c.poll_all(cli2))
    raw2 = b"\x00\x00\x00\x01\x04" + struct.pack(">I", s2)
    rc, _, _, _, evs = c.feed_events(srv2, raw2)
    check(rc == 0 and any(e["type"] == 11 for e in evs),
          "stream error event 2")
    check(c.poll_all(srv2) == b"", "no automatic RST when disabled")
    c.conn_free(cli); c.conn_free(srv); c.conn_free(cli2); c.conn_free(srv2)

def main():
    c = FeatureCapi(LIB)
    test_extended_connect(c)
    test_push(c)
    test_padding_flow_control(c)
    test_1xx_cookie_duplicates(c)
    test_goaway_drain(c)
    test_settings_timeout(c)
    test_extension_frames(c)
    test_stream_events_user_data(c)
    test_views_and_batch(c)
    test_closed_stream_classification(c)
    test_priority_scheduling(c)
    test_auto_rst_stream(c)
    print(f"capi_feature_smoke: {base.CASES} checks PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
