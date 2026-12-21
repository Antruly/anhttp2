#!/usr/bin/env python3
"""Minimal h2c server driven by the anhttp2 C ABI driver, used for h2spec."""
import ctypes
import os
import socket
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import capi_driver_smoke as base
from capi_feature_smoke import FeatureCapi

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.environ.get("ANHTTP2_LIB", os.path.join(ROOT, "build", "libanhttp2.so"))
LOCK = threading.Lock()


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18082
    c = FeatureCapi(LIB)
    import ctypes as ct
    L2 = ct.CDLL(LIB)
    build_rst = L2.anhttp2_frame_build_rst_stream
    build_rst.restype = ct.c_int64
    build_rst.argtypes = [ct.c_uint64, ct.c_uint64, ct.c_void_p,
                          ct.c_size_t, ct.POINTER(ct.c_size_t)]

    def drain_write(sock, srv):
        data = c.poll_all(srv)
        if data:
            sock.sendall(data)

    def handle(sock):
        try:
            srv = c.conn_new(1, 16384, 65536, 1000, 65535)
            if srv <= 0:
                return
            c.conn_set_local_settings_ex(srv, 4096, 0, 1000, 65535, 16384, 65536)
            c.conn_local_setting(srv, 8)
            c.conn_set_local_setting(srv, 8, 1)
            c.conn_start(srv)
            drain_write(sock, srv)
            responded = set()
            pending_data = bytearray()
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                with LOCK:
                    pending_data += chunk
                    consumed = 0
                    rc = 0
                    while consumed < len(pending_data):
                        rest = bytes(pending_data[consumed:])
                        buf = ct.create_string_buffer(rest) if rest else None
                        ptr = ct.cast(buf, ct.c_void_p) if buf is not None else None
                        cons = ct.c_size_t(0)
                        ec = ct.c_size_t(0)
                        es = ct.c_size_t(0)
                        rc = c.conn_feed(srv, ptr, len(rest), ct.byref(cons),
                                         ct.byref(ec), ct.byref(es))
                        if rc < 0:
                            break
                        consumed += cons.value
                        if rc == 2 or cons.value == 0:
                            break
                        # Drain all events for this feed and respond.
                        rsts = []
                        for i in range(c.conn_event_count(srv)):
                            et = c.conn_event_type(srv, i)
                            sid = c.conn_event_stream(srv, i)
                            if et == 2:  # HEADERS
                                if sid not in responded and c.conn_stream_state(srv, sid) >= 0:
                                    arr, refs = c.headers([(b":status", b"200")])
                                    if c.conn_submit_response(srv, sid, arr, 1, False) == 0:
                                        c.submit_data(srv, sid, b"success", True)
                                        responded.add(sid)
                            elif et == 11:  # STREAM_ERROR
                                code = c.conn_event_aux1(srv, i)
                                rsts.append((sid, code))
                        out = c.poll_all(srv)
                        for sid, code in rsts:
                            obuf = ct.create_string_buffer(64)
                            n = ct.c_size_t(0)
                            if build_rst(sid, code, obuf, 64, ct.byref(n)) == 0:
                                out += obuf.raw[:n.value]
                        if out:
                            sock.sendall(out)
                        if rc == 2 or consumed >= len(pending_data):
                            break
                    if rc == 2:
                        # flush GOAWAY if auto policy queued one, then close
                        out = c.poll_all(srv)
                        if out:
                            sock.sendall(out)
                        break
                    pending_data = bytearray(pending_data[consumed:])
                    if rc == 0 and not pending_data:
                        pass
                    if rc != 2 and len(pending_data) > 0:
                        # feed returned MORE/partial with no progress guard
                        break
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            try:
                sock.close()
            except OSError:
                pass
            try:
                with LOCK:
                    c.conn_free(srv)
            except Exception:
                pass

    ss = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    ss.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    ss.bind(("127.0.0.1", port))
    ss.listen(64)
    sys.stderr.write(f"h2spec_server listening on 127.0.0.1:{port}\n")
    sys.stderr.flush()
    while True:
        conn, _ = ss.accept()
        t = threading.Thread(target=handle, args=(conn,), daemon=True)
        t.start()


if __name__ == "__main__":
    main()
