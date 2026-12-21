#define _POSIX_C_SOURCE 200809L
/* Full-flow benchmark: anhttp2 C ABI driver vs nghttp2 client/server
 * sessions over the same in-memory wire operations. Not HttpArena. */
#include "anhttp2.h"
#include <nghttp2/nghttp2.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}
static volatile uint64_t g_sink;

/* ---------------- anhttp2 driver helpers ---------------- */
typedef struct {
    anhttp2_conn cli, srv;
    uint8_t buf[131072];
} an_pair;

static int an_drain(anhttp2_conn c, uint8_t *out, size_t cap, size_t *len) {
    size_t total = 0;
    for (;;) {
        uint64_t n = anhttp2_conn_outgoing_len(c);
        if (!n) break;
        if (n > cap - total) return 0;
        size_t got = 0;
        if (anhttp2_conn_poll(c, out + total, (size_t)n, &got) != ANHTTP2_OK)
            return 0;
        total += got;
    }
    *len = total;
    return 1;
}
static int an_feed(anhttp2_conn c, const uint8_t *data, size_t len) {
    uint64_t cons = 0, ec = 0, es = 0;
    int64_t rc = anhttp2_conn_feed(c, data, len, &cons, &ec, &es);
    return rc == ANHTTP2_FEED_OK || rc == ANHTTP2_FEED_MORE;
}
static int an_pair_init(an_pair *p, uint64_t cli_iw) {
    memset(p, 0, sizeof(*p));
    p->cli = anhttp2_conn_new(ANHTTP2_ROLE_CLIENT, 16384, 65536, 1000, cli_iw);
    p->srv = anhttp2_conn_new(ANHTTP2_ROLE_SERVER, 16384, 65536, 1000, 65535);
    if (p->cli <= 0 || p->srv <= 0) return 0;
    if (anhttp2_conn_set_local_settings_ex(p->cli, 4096, 1, 1000, cli_iw,
                                           16384, 65536) != ANHTTP2_OK ||
        anhttp2_conn_set_local_settings_ex(p->srv, 4096, 0, 1000, 65535,
                                           16384, 65536) != ANHTTP2_OK)
        return 0;
    if (anhttp2_conn_start(p->cli) != ANHTTP2_OK ||
        anhttp2_conn_start(p->srv) != ANHTTP2_OK)
        return 0;
    size_t n = 0;
    for (int round = 0; round < 3; round++) {
        if (!an_drain(p->cli, p->buf, sizeof(p->buf), &n)) return 0;
        if (!an_feed(p->srv, p->buf, n)) return 0;
        if (!an_drain(p->srv, p->buf, sizeof(p->buf), &n)) return 0;
        if (!an_feed(p->cli, p->buf, n)) return 0;
    }
    return 1;
}
static void an_pair_free(an_pair *p) {
    anhttp2_conn_free(p->cli);
    anhttp2_conn_free(p->srv);
}

/* ---------------- nghttp2 session helpers ---------------- */
typedef struct {
    uint64_t data_bytes;
    uint64_t frames;
} ng_state;
static int ng_on_frame(nghttp2_session *s, const nghttp2_frame *f, void *ud) {
    (void)s;
    ng_state *st = ud;
    st->frames++;
    if (f->hd.type == NGHTTP2_DATA) st->data_bytes += f->hd.length;
    return 0;
}
static int ng_on_data(nghttp2_session *s, uint8_t flags, int32_t sid,
                      const uint8_t *data, size_t len, void *ud) {
    (void)s; (void)flags; (void)sid; (void)data;
    ng_state *st = ud;
    st->data_bytes += len;
    return 0;
}
typedef struct {
    const uint8_t *data;
    size_t len, off;
} ng_body;
static nghttp2_ssize ng_read_cb(nghttp2_session *s, int32_t sid, uint8_t *buf,
                                size_t len, uint32_t *flags,
                                nghttp2_data_source *source, void *ud) {
    (void)s; (void)sid; (void)ud;
    ng_body *b = source->ptr;
    size_t n = b->len - b->off;
    if (n > len) n = len;
    if (n) memcpy(buf, b->data + b->off, n);
    b->off += n;
    if (b->off == b->len) *flags |= NGHTTP2_DATA_FLAG_EOF;
    return (nghttp2_ssize)n;
}
typedef struct {
    nghttp2_session *cli, *srv;
    nghttp2_session_callbacks *cb;
    ng_state cs, ss;
    uint8_t out[131072];
} ng_pair;
static int ng_send_feed(nghttp2_session *from, nghttp2_session *to) {
    for (;;) {
        const uint8_t *data = NULL;
        nghttp2_ssize n = nghttp2_session_mem_send(from, &data);
        if (n < 0) return 0;
        if (n == 0) return 1;
        if (nghttp2_session_mem_recv(to, data, (size_t)n) < 0) return 0;
    }
}
static int ng_pair_init(ng_pair *p, uint64_t cli_iw) {
    memset(p, 0, sizeof(*p));
    if (nghttp2_session_callbacks_new(&p->cb) != 0) return 0;
    nghttp2_session_callbacks_set_on_frame_recv_callback(p->cb, ng_on_frame);
    nghttp2_session_callbacks_set_on_data_chunk_recv_callback(p->cb, ng_on_data);
    if (nghttp2_session_client_new(&p->cli, p->cb, &p->cs) != 0) return 0;
    if (nghttp2_session_server_new(&p->srv, p->cb, &p->ss) != 0) return 0;
    nghttp2_settings_entry iv[2];
    iv[0].settings_id = NGHTTP2_SETTINGS_INITIAL_WINDOW_SIZE;
    iv[0].value = (uint32_t)cli_iw;
    iv[1].settings_id = NGHTTP2_SETTINGS_MAX_CONCURRENT_STREAMS;
    iv[1].value = 1000;
    if (nghttp2_submit_settings(p->cli, NGHTTP2_FLAG_NONE, iv, 2) != 0)
        return 0;
    nghttp2_settings_entry sv[2];
    sv[0].settings_id = NGHTTP2_SETTINGS_ENABLE_PUSH;
    sv[0].value = 0;
    sv[1].settings_id = NGHTTP2_SETTINGS_MAX_CONCURRENT_STREAMS;
    sv[1].value = 1000;
    if (nghttp2_submit_settings(p->srv, NGHTTP2_FLAG_NONE, sv, 2) != 0)
        return 0;
    for (int r = 0; r < 3; r++) {
        if (!ng_send_feed(p->cli, p->srv)) return 0;
        if (!ng_send_feed(p->srv, p->cli)) return 0;
    }
    return 1;
}
static void ng_pair_free(ng_pair *p) {
    nghttp2_session_del(p->cli);
    nghttp2_session_del(p->srv);
    nghttp2_session_callbacks_del(p->cb);
}

/* ---------------- request/response setup ---------------- */
static const char *REQ_N[4] = {":method", ":scheme", ":path", ":authority"};
static const char *REQ_V[4] = {"GET", "http", "/", "example.com"};
static const char *STATUS_N = ":status";
static const char *STATUS_V = "200";

static void an_req_hdrs(anhttp2_header h[4]) {
    memset(h, 0, 4 * sizeof(anhttp2_header));
    for (int i = 0; i < 4; i++) {
        h[i].name = (const uint8_t *)REQ_N[i];
        h[i].name_len = strlen(REQ_N[i]);
        h[i].value = (const uint8_t *)REQ_V[i];
        h[i].value_len = strlen(REQ_V[i]);
    }
}
static void an_status_hdr(anhttp2_header *h) {
    memset(h, 0, sizeof(*h));
    h->name = (const uint8_t *)STATUS_N;
    h->name_len = 7;
    h->value = (const uint8_t *)STATUS_V;
    h->value_len = 3;
}
static void ng_req_hdrs(nghttp2_nv nv[4]) {
    for (int i = 0; i < 4; i++) {
        nv[i].name = (uint8_t *)REQ_N[i];
        nv[i].namelen = strlen(REQ_N[i]);
        nv[i].value = (uint8_t *)REQ_V[i];
        nv[i].valuelen = strlen(REQ_V[i]);
        nv[i].flags = NGHTTP2_NV_FLAG_NONE;
    }
}
static void ng_status_hdr(nghttp2_nv *nv) {
    nv->name = (uint8_t *)STATUS_N;
    nv->namelen = 7;
    nv->value = (uint8_t *)STATUS_V;
    nv->valuelen = 3;
    nv->flags = NGHTTP2_NV_FLAG_NONE;
}

static uint64_t run_an(int wl, long iters) {
    static uint8_t body[32768];
    memset(body, 'x', sizeof(body));
    uint64_t cli_iw = wl == 2 ? 128 : 65535;
    an_pair p;
    if (!an_pair_init(&p, cli_iw)) return 0;
    anhttp2_header req[4], st;
    an_req_hdrs(req);
    an_status_hdr(&st);
    uint64_t t0 = now_ns();
    uint64_t chk = 0;
    for (long it = 0; it < iters; it++) {
        uint64_t sid = 0;
        if (anhttp2_conn_submit_request(p.cli, req, 4, 1, &sid) != 0)
            return 0;
        size_t n = 0;
        if (wl == 5) { /* close: request then immediate client RST */
            if (anhttp2_conn_submit_rst_stream(p.cli, sid, 8) != 0) return 0;
            if (!an_drain(p.cli, p.buf, sizeof(p.buf), &n)) return 0;
            if (!an_feed(p.srv, p.buf, n)) return 0;
            chk ^= sid;
            continue;
        }
        if (!an_drain(p.cli, p.buf, sizeof(p.buf), &n)) return 0;
        if (!an_feed(p.srv, p.buf, n)) return 0;
        if (wl == 4) { /* push */
            uint64_t psid = 0;
            if (anhttp2_conn_submit_push_promise(p.srv, sid, req, 4, &psid) != 0)
                return 0;
            if (anhttp2_conn_submit_response(p.srv, psid, &st, 1, 1) != 0)
                return 0;
            if (!an_drain(p.srv, p.buf, sizeof(p.buf), &n)) return 0;
            if (!an_feed(p.cli, p.buf, n)) return 0;
            if (anhttp2_conn_submit_response(p.srv, sid, &st, 1, 1) != 0)
                return 0;
            if (!an_drain(p.srv, p.buf, sizeof(p.buf), &n)) return 0;
            if (!an_feed(p.cli, p.buf, n)) return 0;
            chk ^= psid;
            continue;
        }
        if (wl == 0) { /* no body */
            if (anhttp2_conn_submit_response(p.srv, sid, &st, 1, 1) != 0)
                return 0;
            if (!an_drain(p.srv, p.buf, sizeof(p.buf), &n)) return 0;
            if (!an_feed(p.cli, p.buf, n)) return 0;
            chk ^= sid;
            continue;
        }
        size_t blen = wl == 1 ? 1024 : (wl == 2 ? 1024 : 32768);
        if (anhttp2_conn_submit_response(p.srv, sid, &st, 1, 0) != 0)
            return 0;
        if (anhttp2_conn_submit_data(p.srv, sid, body, blen, 1) < 0) return 0;
        /* Pump both directions until all body bytes reach the client. */
        for (int round = 0; round < 200; round++) {
            if (!an_drain(p.srv, p.buf, sizeof(p.buf), &n)) return 0;
                if (n && !an_feed(p.cli, p.buf, n)) return 0;
            uint64_t ec = anhttp2_conn_event_count(p.cli);
            for (uint64_t i = 0; i < ec; i++) {
                if (anhttp2_conn_event_type(p.cli, (size_t)i) == ANHTTP2_EV_DATA) {
                    chk += anhttp2_conn_event_len(p.cli, (size_t)i);
                }
            }
            if (!an_drain(p.cli, p.buf, sizeof(p.buf), &n)) return 0;
            if (n && !an_feed(p.srv, p.buf, n)) return 0;
            if (anhttp2_conn_stream_state(p.cli, sid) == -1) break;
        }
    }
    uint64_t t1 = now_ns();
    g_sink = chk;
    an_pair_free(&p);
    return t1 - t0;
}

static uint64_t run_ng(int wl, long iters) {
    static uint8_t body[32768];
    memset(body, 'x', sizeof(body));
    uint64_t cli_iw = wl == 2 ? 128 : 65535;
    ng_pair p;
    if (!ng_pair_init(&p, cli_iw)) return 0;
    nghttp2_nv req[4], st;
    ng_req_hdrs(req);
    ng_status_hdr(&st);
    uint64_t t0 = now_ns();
    uint64_t chk = 0;
    for (long it = 0; it < iters; it++) {
        int32_t sid = nghttp2_submit_request(p.cli, NULL, req, 4, NULL, NULL);
        if (sid < 0) return 0;
        if (wl == 5) {
            if (nghttp2_submit_rst_stream(p.cli, NGHTTP2_FLAG_NONE, sid, NGHTTP2_CANCEL) != 0)
                return 0;
            if (!ng_send_feed(p.cli, p.srv)) return 0;
            chk ^= (uint64_t)sid;
            continue;
        }
        if (!ng_send_feed(p.cli, p.srv)) return 0;
        if (wl == 4) {
            int32_t psid = nghttp2_submit_push_promise(p.srv, NGHTTP2_FLAG_NONE,
                                                       sid, req, 4, NULL);
            if (psid < 0) return 0;
            if (nghttp2_submit_response(p.srv, psid, &st, 1, NULL) != 0)
                return 0;
            if (nghttp2_submit_response(p.srv, sid, &st, 1, NULL) != 0)
                return 0;
            if (!ng_send_feed(p.srv, p.cli)) return 0;
            chk ^= (uint64_t)psid;
            continue;
        }
        if (wl == 0) {
            if (nghttp2_submit_response(p.srv, sid, &st, 1, NULL) != 0)
                return 0;
            if (!ng_send_feed(p.srv, p.cli)) return 0;
            chk ^= (uint64_t)sid;
            continue;
        }
        size_t blen = wl == 1 ? 1024 : (wl == 2 ? 1024 : 32768);
        ng_body b = {body, blen, 0};
        nghttp2_data_provider pr;
        pr.source.ptr = &b;
        pr.read_callback = ng_read_cb;
        if (nghttp2_submit_response(p.srv, sid, &st, 1, &pr) != 0) return 0;
        uint64_t got = 0;
        for (int round = 0; round < 300; round++) {
            uint64_t before = p.cs.data_bytes;
            if (!ng_send_feed(p.srv, p.cli)) return 0;
            got = p.cs.data_bytes - before;
            if (!ng_send_feed(p.cli, p.srv)) return 0;
            if (b.off == b.len && p.ss.frames > 0) {
                /* check stream closed on client via pending send drain */
            }
            p.cs.frames = p.ss.frames = 0;
            if (b.off == b.len) break;
        }
        chk += got;
    }
    uint64_t t1 = now_ns();
    g_sink = chk;
    ng_pair_free(&p);
    return t1 - t0;
}

int main(int argc, char **argv) {
    if (argc < 3) { fprintf(stderr, "usage: %s anhttp2|nghttp2 iters\n", argv[0]); return 2; }
    int is_an = strcmp(argv[1], "anhttp2") == 0;
    long iters = atol(argv[2]);
    const char *names[6] = {
        "flow_request_response", "flow_request_response_1k",
        "flow_small_window", "flow_large_stream",
        "flow_push_promise", "flow_close_rst"};
    for (int wl = 0; wl < 6; wl++) {
        long n = iters;
        if (wl == 3) n = iters / 8 > 0 ? iters / 8 : 1;
        if (wl == 1) n = iters / 2 > 0 ? iters / 2 : 1;
        uint64_t ns = is_an ? run_an(wl, n) : run_ng(wl, n);
        if (!ns) { fprintf(stderr, "failed wl=%s impl=%s\n", names[wl], argv[1]); return 3; }
        printf("%s %s %ld %llu\n", names[wl], argv[1], n, (unsigned long long)ns); fflush(stdout);
    }
    return 0;
}
