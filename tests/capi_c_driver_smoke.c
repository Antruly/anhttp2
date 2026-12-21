/* C11 smoke test for the anhttp2 bidirectional connection driver C ABI. */
#include "anhttp2.h"

#include <stddef.h>
#include <stdio.h>
#include <string.h>

static int checks = 0;

#define CHECK(cond, what)                                                    \
    do {                                                                     \
        checks++;                                                            \
        if (!(cond)) {                                                       \
            fprintf(stderr, "capi_c_driver_smoke FAIL: %s (line %d)\n",      \
                    (what), __LINE__);                                       \
            return 1;                                                        \
        }                                                                    \
    } while (0)

static int feed_all(anhttp2_conn conn, const uint8_t *data, size_t len) {
    uint64_t consumed = 0xDEAD, errcode = 0xDEAD, stream = 0xDEAD;
    int64_t rc = anhttp2_conn_feed(conn, data, len, &consumed, &errcode,
                                   &stream);
    return rc == ANHTTP2_FEED_OK && consumed == len && errcode == 0;
}

static int poll_all(anhttp2_conn conn, uint8_t *buf, size_t cap,
                    size_t *out_len) {
    size_t total = 0;
    while (anhttp2_conn_outgoing_len(conn) > 0) {
        size_t n = 0;
        if (total >= cap) return 0;
        int64_t rc = anhttp2_conn_poll(conn, buf + total, cap - total, &n);
        if (rc != ANHTTP2_OK || n == 0) return 0;
        total += n;
    }
    *out_len = total;
    return 1;
}

static void make_hdr(anhttp2_header *h, const char *name, const char *value) {
    memset(h, 0, sizeof(*h));
    h->name = (const uint8_t *)name;
    h->name_len = strlen(name);
    h->value = (const uint8_t *)value;
    h->value_len = strlen(value);
}

int main(void) {
    CHECK(sizeof(anhttp2_setting) == 16, "setting struct size 16");
    CHECK(offsetof(anhttp2_setting, id) == 0 &&
              offsetof(anhttp2_setting, value) == 8,
          "setting struct offsets");

    anhttp2_conn cli = anhttp2_conn_new(ANHTTP2_ROLE_CLIENT, 16384, 65536,
                                        100, 65535);
    anhttp2_conn srv = anhttp2_conn_new(ANHTTP2_ROLE_SERVER, 16384, 65536,
                                        100, 65535);
    CHECK(cli > 0 && srv > 0, "conn new");
    CHECK(anhttp2_conn_get_auto(cli) ==
              (ANHTTP2_AUTO_SETTINGS_ACK | ANHTTP2_AUTO_PING_ACK |
               ANHTTP2_AUTO_WINDOW_UPDATE | ANHTTP2_AUTO_GOAWAY),
          "default auto flags");
    CHECK(anhttp2_conn_set_local_settings_ex(cli, 4096, 1, 100, 65535, 16384,
                                             65536) == ANHTTP2_OK,
          "client local settings ex");
    CHECK(anhttp2_conn_set_local_settings_ex(srv, 4096, 0, 100, 65535, 16384,
                                             65536) == ANHTTP2_OK,
          "server local settings ex");
    CHECK(anhttp2_conn_start(cli) == ANHTTP2_OK &&
              anhttp2_conn_start(srv) == ANHTTP2_OK,
          "start");
    CHECK(anhttp2_conn_start(cli) == ANHTTP2_OK, "start idempotent");

    uint8_t cwire[16384], swire[16384], ack[4096];
    size_t clen = 0, slen = 0, alen = 0;
    CHECK(poll_all(cli, cwire, sizeof(cwire), &clen) && clen > 24 &&
              memcmp(cwire, "PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n", 24) == 0,
          "client preface and settings");
    CHECK(poll_all(srv, swire, sizeof(swire), &slen) && slen >= 9 &&
              swire[3] == 4, "server initial SETTINGS");
    CHECK(feed_all(srv, cwire, clen), "feed client handshake");
    CHECK(feed_all(cli, swire, slen), "feed server handshake");
    CHECK(anhttp2_conn_outgoing_len(srv) > 0, "auto settings ack queued");
    CHECK(poll_all(srv, ack, sizeof(ack), &alen) && alen == 9 &&
              ack[3] == 4 && (ack[4] & 1) == 1,
          "server auto SETTINGS ACK");
    CHECK(feed_all(cli, ack, alen), "feed settings ack");
    CHECK(poll_all(cli, ack, sizeof(ack), &alen) && alen == 9 &&
              ack[3] == 4 && (ack[4] & 1) == 1,
          "client auto SETTINGS ACK");
    CHECK(feed_all(srv, ack, alen), "feed client settings ack");
    CHECK(anhttp2_conn_settings_frames_sent(cli) == 1 &&
              anhttp2_conn_settings_frames_acked(cli) == 1 &&
              anhttp2_conn_settings_frames_sent(srv) == 1 &&
              anhttp2_conn_settings_frames_acked(srv) == 1,
          "settings ack accounting");
    CHECK((anhttp2_conn_state_flags(cli) & ANHTTP2_CONN_LOCAL_SETTINGS_ACKED) &&
              (anhttp2_conn_state_flags(srv) &
               ANHTTP2_CONN_PEER_SETTINGS_RECEIVED),
          "handshake state flags");
    CHECK(anhttp2_conn_peer_setting(srv, 4) == 65535 &&
              anhttp2_conn_local_setting(srv, 2) == 0,
          "settings getters");

    /* Client request with END_STREAM. */
    anhttp2_header req[4];
    make_hdr(&req[0], ":method", "GET");
    make_hdr(&req[1], ":scheme", "http");
    make_hdr(&req[2], ":path", "/c-smoke");
    make_hdr(&req[3], ":authority", "example.com");
    uint64_t sid = 0;
    CHECK(anhttp2_conn_submit_request(cli, req, 4, true, &sid) == ANHTTP2_OK &&
              sid == 1,
          "submit request");
    CHECK(poll_all(cli, cwire, sizeof(cwire), &clen), "poll request");
    CHECK(feed_all(srv, cwire, clen), "feed request");
    CHECK(anhttp2_conn_event_count(srv) == 1 &&
              anhttp2_conn_event_type(srv, 0) == ANHTTP2_EV_HEADERS &&
              anhttp2_conn_event_stream(srv, 0) == sid &&
              anhttp2_conn_event_header_count(srv, 0) == 4,
          "server request event");
    uint8_t hbuf[64];
    size_t hlen = 0;
    CHECK(anhttp2_conn_event_header_value(srv, 0, 2, hbuf, sizeof(hbuf),
                                          &hlen) == ANHTTP2_OK &&
              hlen == 8 && memcmp(hbuf, "/c-smoke", 8) == 0,
          "request path value");

    /* Server response headers + DATA. */
    anhttp2_header resp[2];
    make_hdr(&resp[0], ":status", "200");
    make_hdr(&resp[1], "content-type", "text/plain");
    CHECK(anhttp2_conn_submit_response(srv, sid, resp, 2, false) ==
              ANHTTP2_OK,
          "submit response");
    CHECK(anhttp2_conn_submit_data(srv, sid, (const uint8_t *)"hello", 5,
                                   true) == 5,
          "submit data");
    CHECK(poll_all(srv, swire, sizeof(swire), &slen), "poll response");
    CHECK(feed_all(cli, swire, slen), "feed response");
    CHECK(anhttp2_conn_event_count(cli) == 2 &&
              anhttp2_conn_event_type(cli, 0) == ANHTTP2_EV_HEADERS &&
              anhttp2_conn_event_type(cli, 1) == ANHTTP2_EV_DATA &&
              anhttp2_conn_event_flags(cli, 1) & 1,
          "client response events");
    uint8_t payload[16];
    CHECK(anhttp2_conn_event_data(cli, 1, payload, sizeof(payload), &hlen) ==
                  ANHTTP2_OK &&
              hlen == 5 && memcmp(payload, "hello", 5) == 0,
          "response data");
    CHECK(anhttp2_conn_stream_state(cli, sid) == -1,
          "closed stream removed");

    /* PING auto ACK. */
    CHECK(anhttp2_conn_submit_ping(cli, 0x1122334455667788ULL, false) ==
              ANHTTP2_OK,
          "submit ping");
    CHECK(poll_all(cli, cwire, sizeof(cwire), &clen) && clen == 17 &&
              cwire[3] == 6,
          "ping frame");
    CHECK(feed_all(srv, cwire, clen), "feed ping");
    CHECK(anhttp2_conn_event_type(srv, 0) == ANHTTP2_EV_PING &&
              anhttp2_conn_event_ping_opaque(srv, 0) ==
                  0x1122334455667788ULL,
          "ping event");
    CHECK(poll_all(srv, swire, sizeof(swire), &slen) && slen == 17 &&
              (swire[4] & 1) == 1,
          "auto ping ack");
    CHECK(feed_all(cli, swire, slen), "feed ping ack");
    CHECK(anhttp2_conn_event_type(cli, 0) == ANHTTP2_EV_PING &&
              anhttp2_conn_event_flags(cli, 0) == 1,
          "ping ack event");

    /* Partial poll drain preserves every byte. */
    CHECK(anhttp2_conn_submit_ping(cli, 0x0102030405060708ULL, false) ==
              ANHTTP2_OK,
          "submit ping for partial poll");
    uint8_t part[64];
    size_t total = 0;
    while (anhttp2_conn_outgoing_len(cli) > 0) {
        uint8_t small[3];
        size_t n = 0;
        CHECK(anhttp2_conn_poll(cli, small, sizeof(small), &n) == ANHTTP2_OK &&
                  n > 0 && n <= sizeof(small),
              "partial poll");
        CHECK(total + n <= sizeof(part), "partial buffer fits");
        memcpy(part + total, small, n);
        total += n;
    }
    CHECK(total == 17, "partial poll total bytes");
    CHECK(feed_all(srv, part, total), "feed partial polled ping");
    CHECK(anhttp2_conn_event_type(srv, 0) == ANHTTP2_EV_PING &&
              anhttp2_conn_event_ping_opaque(srv, 0) ==
                  0x0102030405060708ULL,
          "partial polled ping event");

    /* Error and invalid-handle paths. */
    size_t n = 0;
    CHECK(anhttp2_conn_submit_ping(cli, 99, false) == ANHTTP2_OK,
          "submit ping for size query");
    CHECK(anhttp2_conn_poll(cli, NULL, 0, &n) ==
                  ANHTTP2_ERR_BUFFER_TOO_SMALL &&
              n == 17,
          "poll size query");
    CHECK(poll_all(cli, cwire, sizeof(cwire), &clen) && clen == 17,
          "drain size-query ping");
    CHECK(anhttp2_conn_poll(0, NULL, 0, &n) ==
              ANHTTP2_ERR_INVALID_ARGUMENT,
          "poll invalid handle");
    CHECK(anhttp2_conn_submit_request(srv, req, 4, true, &sid) ==
              ANHTTP2_ERR_INVALID_ARGUMENT,
          "server submit_request rejected");
    CHECK(anhttp2_conn_submit_response(cli, sid, resp, 2, true) ==
              ANHTTP2_ERR_INVALID_ARGUMENT,
          "client submit_response rejected");
    CHECK(anhttp2_conn_submit_data(cli, 99, (const uint8_t *)"x", 1, true) <
              0,
          "unknown stream data rejected");
    anhttp2_conn_submit_goaway(cli, 1, 0, NULL, 0);
    CHECK(poll_all(cli, cwire, sizeof(cwire), &clen) && clen >= 17 &&
              cwire[3] == 7,
          "GOAWAY frame");

    anhttp2_conn_free(cli);
    anhttp2_conn_free(srv);
    anhttp2_conn_free(0);
    printf("capi_c_driver_smoke: %d checks PASS\n", checks);
    return 0;
}
