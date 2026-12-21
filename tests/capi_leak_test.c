/* C11 leak/RSS regression test for the anhttp2 connection driver C ABI. */
#include "anhttp2.h"

#include <malloc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static long rss_kb(void) {
    FILE *f = fopen("/proc/self/status", "r");
    char line[256];
    long v = 0;
    if (!f) return 0;
    while (fgets(line, sizeof(line), f)) {
        if (strncmp(line, "VmRSS:", 6) == 0) {
            sscanf(line + 6, "%ld", &v);
            break;
        }
    }
    fclose(f);
    return v;
}

static int drain(anhttp2_conn c, uint8_t *buf, size_t cap, size_t *out) {
    size_t total = 0;
    for (;;) {
        uint64_t n = anhttp2_conn_outgoing_len(c);
        if (n == 0) break;
        size_t want = (size_t)n;
        if (want > cap - total) return 0;
        size_t got = 0;
        if (anhttp2_conn_poll(c, buf + total, want, &got) != ANHTTP2_OK)
            return 0;
        total += got;
    }
    *out = total;
    return 1;
}

static int run_cycle(long iters, size_t blen, int warmup) {
    anhttp2_conn srv = anhttp2_conn_new(ANHTTP2_ROLE_SERVER, 16384, 65536,
                                        100, 65535);
    anhttp2_conn cli = anhttp2_conn_new(ANHTTP2_ROLE_CLIENT, 16384, 65536,
                                        100, 65535);
    if (srv <= 0 || cli <= 0) return 1;
    if (anhttp2_conn_set_local_settings_ex(srv, 4096, 0, 100, 65535, 16384,
                                           65536) != ANHTTP2_OK ||
        anhttp2_conn_set_local_settings_ex(cli, 4096, 0, 100, 65535, 16384,
                                           65536) != ANHTTP2_OK)
        return 1;
    anhttp2_setting sets[2];
    memset(sets, 0, sizeof(sets));
    sets[0].id = 2;
    sets[0].value = 0;
    sets[1].id = 3;
    sets[1].value = 100;
    if (anhttp2_conn_queue_preface(cli) != ANHTTP2_OK ||
        anhttp2_conn_submit_settings(cli, sets, 2) != ANHTTP2_OK ||
        anhttp2_conn_submit_settings(srv, sets, 2) != ANHTTP2_OK)
        return 1;
    static uint8_t wire[262144];
    size_t n = 0;
    uint64_t cons = 0, ec = 0, es = 0;
    if (!drain(cli, wire, sizeof(wire), &n)) return 1;
    anhttp2_conn_feed(srv, wire, n, &cons, &ec, &es);
    if (!drain(srv, wire, sizeof(wire), &n)) return 1;
    anhttp2_conn_feed(cli, wire, n, &cons, &ec, &es);

    static const char *names[4] = {":method", ":scheme", ":authority", ":path"};
    static const char *vals[4] = {"GET", "http", "localhost", "/"};
    anhttp2_header h[4];
    memset(h, 0, sizeof(h));
    for (int i = 0; i < 4; i++) {
        h[i].name = (const uint8_t *)names[i];
        h[i].name_len = strlen(names[i]);
        h[i].value = (const uint8_t *)vals[i];
        h[i].value_len = strlen(vals[i]);
    }
    char lenbuf[32];
    snprintf(lenbuf, sizeof(lenbuf), "%zu", blen);
    const char *rn[2] = {":status", "content-length"};
    const char *rv[2] = {"200", lenbuf};
    anhttp2_header rh[2];
    memset(rh, 0, sizeof(rh));
    for (int i = 0; i < 2; i++) {
        rh[i].name = (const uint8_t *)rn[i];
        rh[i].name_len = strlen(rn[i]);
        rh[i].value = (const uint8_t *)rv[i];
        rh[i].value_len = strlen(rv[i]);
    }
    static uint8_t body[16384];
    memset(body, 'x', sizeof(body));
    long base = rss_kb();
    for (long it = 0; it < iters; it++) {
        uint64_t sid = 0;
        if (anhttp2_conn_submit_request(cli, h, 4, 1, &sid) < 0) return 1;
        if (!drain(cli, wire, sizeof(wire), &n)) return 1;
        if (anhttp2_conn_feed(srv, wire, n, &cons, &ec, &es) >= 2) return 1;
        size_t nev = anhttp2_conn_event_count(srv);
        uint64_t ss = 0;
        for (size_t i = 0; i < nev; i++) {
            if (anhttp2_conn_event_type(srv, i) == ANHTTP2_EV_HEADERS)
                ss = anhttp2_conn_event_stream(srv, i);
        }
        if (!ss) return 1;
        if (anhttp2_conn_submit_response(srv, ss, rh, 2, blen == 0) < 0)
            return 1;
        if (blen > 0 && anhttp2_conn_submit_data(srv, ss, body, blen, 1) < 0)
            return 1;
        if (!drain(srv, wire, sizeof(wire), &n)) return 1;
        if (anhttp2_conn_feed(cli, wire, n, &cons, &ec, &es) >= 2) return 1;
        anhttp2_conn_event_count(cli);
        if (warmup && it == 49) base = rss_kb();
    }
    long mid = rss_kb();
    anhttp2_conn_free(cli);
    anhttp2_conn_free(srv);
    malloc_trim(0);
    long after = rss_kb();
    long growth = mid - base;
    printf("leak blen=%zu iters=%ld base=%ld mid=%ld growth_kb=%ld after=%ld\n",
           blen, iters, base, mid, growth, after);
    if (growth > 256) {
        fprintf(stderr, "FAIL: RSS grew %ld KB for %ld requests\n", growth, iters);
        return 1;
    }
    if (after > mid + 64) {
        fprintf(stderr, "FAIL: RSS did not settle after conn_free (%ld -> %ld)\n",
                mid, after);
        return 1;
    }
    return 0;
}

int main(void) {
    if (run_cycle(1000, 0, 1)) return 1;
    if (run_cycle(1000, 1024, 1)) return 1;
    if (run_cycle(1000, 16384, 1)) return 1;
    if (run_cycle(100000, 1, 1)) return 1;
    printf("capi_leak_test: PASS\n");
    return 0;
}
