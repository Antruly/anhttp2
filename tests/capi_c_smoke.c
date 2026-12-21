/* C11 smoke test for the anhttp2 C ABI shared library. */
#include "anhttp2.h"

#include <stddef.h>
#include <stdio.h>
#include <string.h>

static int checks = 0;

#define CHECK(cond, what)                                                    \
    do {                                                                     \
        checks++;                                                            \
        if (!(cond)) {                                                       \
            fprintf(stderr, "capi_c_smoke FAIL: %s (line %d)\n", (what),     \
                    __LINE__);                                               \
            return 1;                                                        \
        }                                                                    \
    } while (0)

static const char *part_ptr(const char *s) { return s; }

int main(void) {
    CHECK(sizeof(anhttp2_header) == 40, "header record size 40");
    CHECK(offsetof(anhttp2_header, name) == 0, "name offset");
    CHECK(offsetof(anhttp2_header, name_len) == 8, "name_len offset");
    CHECK(offsetof(anhttp2_header, value) == 16, "value offset");
    CHECK(offsetof(anhttp2_header, value_len) == 24, "value_len offset");
    CHECK(offsetof(anhttp2_header, flags) == 32, "flags offset");

    /* RFC 7541 C.1.1 request without Huffman coding. */
    static const uint8_t c1[] = {
        0x82, 0x86, 0x84, 0x41, 0x0f, 'w', 'w', 'w', '.', 'e', 'x', 'a', 'm',
        'p', 'l', 'e', '.', 'c', 'o', 'm'};

    anhttp2_hpack_encoder enc = anhttp2_hpack_encoder_new(4096);
    CHECK(enc > 0, "encoder new");
    CHECK(anhttp2_hpack_encoder_set_huffman(enc, false) == ANHTTP2_OK,
          "set huffman off");
    const char *names[4] = {":method", ":scheme", ":path", ":authority"};
    const char *values[4] = {"GET", "http", "/", "www.example.com"};
    anhttp2_header hdrs[4];
    memset(hdrs, 0, sizeof(hdrs));
    for (int i = 0; i < 4; i++) {
        hdrs[i].name = (const uint8_t *)names[i];
        hdrs[i].name_len = strlen(names[i]);
        hdrs[i].value = (const uint8_t *)values[i];
        hdrs[i].value_len = strlen(values[i]);
    }
    size_t n = 0xDEAD;
    int64_t rc = anhttp2_hpack_encode_headers(enc, hdrs, 4, NULL, 0, &n);
    CHECK(rc == ANHTTP2_ERR_BUFFER_TOO_SMALL && n == sizeof(c1),
          "encode size query");
    uint8_t small[8];
    memset(small, 0xAA, sizeof(small));
    rc = anhttp2_hpack_encode_headers(enc, hdrs, 4, small, sizeof(small), &n);
    CHECK(rc == ANHTTP2_ERR_BUFFER_TOO_SMALL && n == sizeof(c1),
          "encode too small");
    CHECK(small[0] == 0xAA, "too small leaves buffer untouched");
    uint8_t out[64];
    memset(out, 0xAA, sizeof(out));
    rc = anhttp2_hpack_encode_headers(enc, hdrs, 4, out, sizeof(c1), &n);
    CHECK(rc == ANHTTP2_OK && n == sizeof(c1) &&
              memcmp(out, c1, sizeof(c1)) == 0 && out[n] == 0xAA,
          "encode exact cap without NUL");
    anhttp2_hpack_encoder_free(enc);
    anhttp2_hpack_encoder_free(0);
    enc = anhttp2_hpack_encoder_new(4096);
    CHECK(enc > 0, "encoder new for NUL");
    CHECK(anhttp2_hpack_encoder_set_huffman(enc, false) == ANHTTP2_OK,
          "set huffman off for NUL");
    memset(out, 0xAA, sizeof(out));
    rc = anhttp2_hpack_encode_headers(enc, hdrs, 4, out, sizeof(out), &n);
    CHECK(rc == ANHTTP2_OK && n == sizeof(c1) &&
              memcmp(out, c1, sizeof(c1)) == 0 && out[n] == 0,
          "encode with NUL");
    anhttp2_hpack_encoder_free(enc);

    /* Never-indexed header (sensitive). */
    enc = anhttp2_hpack_encoder_new(4096);
    CHECK(enc > 0, "encoder new 2");
    CHECK(anhttp2_hpack_encoder_set_huffman(enc, false) == ANHTTP2_OK,
          "set huffman off 2");
    anhttp2_header sensitive;
    memset(&sensitive, 0, sizeof(sensitive));
    sensitive.name = (const uint8_t *)"custom";
    sensitive.name_len = 6;
    sensitive.value = (const uint8_t *)"secret";
    sensitive.value_len = 6;
    sensitive.flags = ANHTTP2_HEADER_NEVER_INDEX;
    rc = anhttp2_hpack_encode_headers(enc, &sensitive, 1, NULL, 0, &n);
    CHECK(rc == ANHTTP2_ERR_BUFFER_TOO_SMALL && n == 15, "never-index size");
    rc = anhttp2_hpack_encode_headers(enc, &sensitive, 1, out, sizeof(out), &n);
    CHECK(rc == ANHTTP2_OK && n == 15 && out[0] == 0x10, "never-index encode");
    uint8_t dec_in[15];
    memcpy(dec_in, out, 15);
    anhttp2_hpack_encoder_free(enc);

    /* Decode and header accessors. */
    anhttp2_hpack_decoder dec = anhttp2_hpack_decoder_new(4096);
    CHECK(dec > 0, "decoder new");
    anhttp2_hpack_result res = anhttp2_hpack_decode_block(dec, c1, sizeof(c1));
    CHECK(res > 0, "decode handle");
    CHECK(anhttp2_hpack_result_status(res) == ANHTTP2_HPACK_STATUS_OK,
          "decode ok");
    CHECK(anhttp2_hpack_result_error(res) == ANHTTP2_HPACK_ERR_NONE,
          "decode err none");
    CHECK(anhttp2_hpack_result_header_count(res) == 4, "decoded 4 headers");
    CHECK(anhttp2_hpack_result_table_bytes(res) == 10 + 15 + 32,
          "table bytes after :authority");
    rc = anhttp2_hpack_result_header_name(res, 3, out, sizeof(out), &n);
    CHECK(rc == ANHTTP2_OK && n == 10 && memcmp(out, ":authority", 10) == 0 &&
              out[10] == 0,
          "header name copy");
    rc = anhttp2_hpack_result_header_value(res, 3, out, 3, &n);
    CHECK(rc == ANHTTP2_ERR_BUFFER_TOO_SMALL && n == 15, "header too small");
    rc = anhttp2_hpack_result_header_value(res, 3, out, sizeof(out), &n);
    CHECK(rc == ANHTTP2_OK && n == 15 &&
              memcmp(out, "www.example.com", 15) == 0,
          "header value copy");
    rc = anhttp2_hpack_result_header_value(res, 0, NULL, 0, &n);
    CHECK(rc == ANHTTP2_ERR_BUFFER_TOO_SMALL && n == 3, "header size query");
    rc = anhttp2_hpack_result_header_value(res, 9, out, sizeof(out), &n);
    CHECK(rc == ANHTTP2_ERR_NO_HEADER && n == 0, "header idx range");
    rc = anhttp2_hpack_result_header_value(res, 0, out, sizeof(out), NULL);
    CHECK(rc == ANHTTP2_ERR_INVALID_ARGUMENT, "header null out_len");
    anhttp2_hpack_result_free(res);

    /* Never-indexed decode must not add a dynamic table entry. */
    res = anhttp2_hpack_decode_block(dec, dec_in, sizeof(dec_in));
    CHECK(res > 0 && anhttp2_hpack_result_status(res) == 0 &&
              anhttp2_hpack_result_header_count(res) == 1 &&
              anhttp2_hpack_result_table_bytes(res) == 10 + 15 + 32,
          "never-index decode keeps prior table unchanged");
    rc = anhttp2_hpack_result_header_name(res, 0, out, sizeof(out), &n);
    CHECK(rc == ANHTTP2_OK && n == 6 && memcmp(out, "custom", 6) == 0,
          "never-index name");
    anhttp2_hpack_result_free(res);

    /* Malformed block reports HPACK COMPRESSION error, not NULL. */
    static const uint8_t bad[] = {0x80};
    res = anhttp2_hpack_decode_block(dec, bad, sizeof(bad));
    CHECK(res > 0 && anhttp2_hpack_result_status(res) == ANHTTP2_HPACK_STATUS_ERROR &&
              anhttp2_hpack_result_error(res) == ANHTTP2_HPACK_ERR_INDEX,
          "index 0 error result");
    anhttp2_hpack_result_free(res);
    CHECK(anhttp2_hpack_decode_block(0, c1, sizeof(c1)) == 0, "invalid dec");
    CHECK(anhttp2_hpack_decode_block(dec, NULL, 3) == 0, "NULL input");
    anhttp2_hpack_decoder_free(dec);
    anhttp2_hpack_decoder_free(-1);

    /* Frame builders and parsing. */
    rc = anhttp2_frame_build_ping(true, 0x1122334455667788ULL, NULL, 0, &n);
    CHECK(rc == ANHTTP2_ERR_BUFFER_TOO_SMALL && n == 17, "ping size query");
    rc = anhttp2_frame_build_ping(true, 0x1122334455667788ULL, out,
                                  sizeof(out), &n);
    CHECK(rc == ANHTTP2_OK && n == 17 && out[0] == 0 && out[1] == 0 &&
              out[2] == 8 && out[3] == 6 && out[4] == 1 && out[5] == 0 &&
              out[9] == 0x11 && out[16] == 0x88 && out[17] == 0,
          "ping build");
    anhttp2_frame_result fr = anhttp2_frame_parse(out, n, 16384, 1);
    CHECK(fr > 0, "ping parse handle");
    CHECK(anhttp2_frame_status(fr) == ANHTTP2_FV_FRAME,
          "ping frame status");
    CHECK(anhttp2_frame_type(fr) == 6 && anhttp2_frame_flags(fr) == 1 &&
              anhttp2_frame_stream_id(fr) == 0 &&
              anhttp2_frame_length(fr) == 8 &&
              anhttp2_frame_consumed(fr) == 17 &&
              anhttp2_frame_ping_opaque(fr) == 0x1122334455667788ULL,
          "ping fields");
    uint8_t payload[17];
    rc = anhttp2_frame_payload(fr, payload, sizeof(payload), &n);
    CHECK(rc == ANHTTP2_OK && n == 8 &&
              memcmp(payload, out + 9, 8) == 0, "ping payload copy");
    anhttp2_frame_result_free(fr);

    /* DATA with padding and owned input copy. */
    static const uint8_t abc[3] = {'a', 'b', 'c'};
    uint8_t dbuf[32];
    rc = anhttp2_frame_build_data(1, true, true, 2, abc, 3, 16384, dbuf,
                                  sizeof(dbuf), &n);
    CHECK(rc == ANHTTP2_OK && n == 15, "data build padded");
    fr = anhttp2_frame_parse(dbuf, n, 16384, 1);
    CHECK(fr > 0 && anhttp2_frame_status(fr) == ANHTTP2_FV_FRAME,
          "data parse status");
    CHECK(anhttp2_frame_type(fr) == 0 && anhttp2_frame_flags(fr) == 9 &&
              anhttp2_frame_data_len(fr) == 3 &&
              anhttp2_frame_pad_len(fr) == 2, "data fields");
    memset(dbuf, 'Z', n);
    rc = anhttp2_frame_data(fr, payload, sizeof(payload), &n);
    CHECK(rc == ANHTTP2_OK && n == 3 && memcmp(payload, "abc", 3) == 0,
          "parse result owns input copy");
    anhttp2_frame_result_free(fr);

    /* SETTINGS with settings accessors. */
    static const uint8_t settings[] = {0x00, 0x04, 0x00, 0x00, 0xff, 0xff,
                                       0x00, 0x03, 0x00, 0x00, 0x00, 0x64};
    rc = anhttp2_frame_build_settings(false, settings, sizeof(settings), 16384,
                                      1, dbuf, sizeof(dbuf), &n);
    CHECK(rc == ANHTTP2_OK && n == 21, "settings build");
    fr = anhttp2_frame_parse(dbuf, n, 16384, 1);
    CHECK(fr > 0 && anhttp2_frame_status(fr) == ANHTTP2_FV_FRAME &&
              anhttp2_frame_setting_count(fr) == 2 &&
              anhttp2_frame_setting_id(fr, 0) == 4 &&
              anhttp2_frame_setting_value(fr, 0) == 65535 &&
              anhttp2_frame_setting_id(fr, 1) == 3 &&
              anhttp2_frame_setting_value(fr, 1) == 100 &&
              anhttp2_frame_setting_id(fr, 2) == 0,
          "settings accessors");
    anhttp2_frame_result_free(fr);

    /* HEADERS roundtrip and error classification. */
    static const uint8_t frag[2] = {0x82, 0x86};
    rc = anhttp2_frame_build_headers(3, false, true, false, 0, false, false, 0,
                                     0, frag, 2, 16384, dbuf, sizeof(dbuf), &n);
    CHECK(rc == ANHTTP2_OK, "headers build");
    fr = anhttp2_frame_parse(dbuf, n, 16384, 1);
    CHECK(fr > 0 && anhttp2_frame_status(fr) == ANHTTP2_FV_FRAME &&
              anhttp2_frame_type(fr) == 1 && anhttp2_frame_flags(fr) == 4 &&
              anhttp2_frame_data_len(fr) == 2, "headers parse");
    anhttp2_frame_result_free(fr);
    static const uint8_t c_prio[9] = {0, 0, 4, 2, 0, 0, 0, 0, 1};
    static const uint8_t s_prio[9] = {0, 0, 5, 2, 0, 0, 0, 0, 1};
    (void)c_prio;
    fr = anhttp2_frame_parse(s_prio, sizeof(s_prio), 16384, 1);
    CHECK(fr > 0 && anhttp2_frame_status(fr) == ANHTTP2_FV_INCOMPLETE &&
              anhttp2_frame_need(fr) == 14, "incomplete parse");
    anhttp2_frame_result_free(fr);
    static const uint8_t bad_rst[13] = {0, 0, 4, 3, 0, 0, 0, 0, 0,
                                        0, 0, 0, 8};
    fr = anhttp2_frame_parse(bad_rst, sizeof(bad_rst), 16384, 1);
    CHECK(fr > 0 && anhttp2_frame_status(fr) == ANHTTP2_FV_CONN_ERROR &&
              anhttp2_frame_error_code(fr) == 1, "conn error parse");
    anhttp2_frame_result_free(fr);
    static const uint8_t bad_prio[13] = {0, 0, 4, 2, 0, 0, 0, 0, 1,
                                         0, 0, 0, 0};
    fr = anhttp2_frame_parse(bad_prio, sizeof(bad_prio), 16384, 1);
    CHECK(fr > 0 && anhttp2_frame_status(fr) == ANHTTP2_FV_STREAM_ERROR &&
              anhttp2_frame_error_stream(fr) == 1 &&
              anhttp2_frame_error_code(fr) == 6, "stream error parse");
    anhttp2_frame_result_free(fr);

    /* Builder errors and buffer semantics. */
    CHECK(anhttp2_frame_build_rst_stream(0, 0, NULL, 0, &n) == -101,
          "rst stream 0 protocol error");
    CHECK(anhttp2_frame_build_rst_stream(1, 0, NULL, 0, NULL) ==
              ANHTTP2_ERR_INVALID_ARGUMENT,
          "builder null out_len");
    uint8_t tiny[4];
    CHECK(anhttp2_frame_build_rst_stream(1, 0, tiny, sizeof(tiny), &n) ==
              ANHTTP2_ERR_BUFFER_TOO_SMALL && n == 13,
          "builder too small");
    CHECK(anhttp2_frame_status(0) == -1 && anhttp2_frame_need(0) == 0,
          "invalid frame handle accessors");
    anhttp2_frame_result_free(0);
    anhttp2_frame_result_free(-2);
    CHECK(anhttp2_frame_parse(NULL, 3, 16384, 1) == 0, "frame NULL input");
    CHECK(anhttp2_frame_parse(frag, 2, 16384, 9) == 0, "frame invalid role");

    /* Connection receive-side state machine. */
    static const char preface[] = "PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n";
    uint8_t sframe[32], hframe[64], dframe[32], wframe[32], pframe[32];
    size_t sn = 0, hn = 0, dn = 0, wn = 0, pn = 0;
    CHECK(anhttp2_frame_build_settings(false, NULL, 0, 16384, 1, sframe,
                                       sizeof(sframe), &sn) == ANHTTP2_OK &&
              sn == 9, "settings build empty");
    CHECK(anhttp2_frame_build_headers(1, false, true, false, 0, false, false,
                                      0, 0, c1, sizeof(c1), 16384, hframe,
                                      sizeof(hframe), &hn) == ANHTTP2_OK,
          "headers build c1");
    static const uint8_t hi[2] = {'h', 'i'};
    CHECK(anhttp2_frame_build_data(1, true, false, 0, hi, 2, 16384, dframe,
                                   sizeof(dframe), &dn) == ANHTTP2_OK,
          "data build hi");
    CHECK(anhttp2_frame_build_window_update(0, 123, wframe, sizeof(wframe),
                                            &wn) == ANHTTP2_OK,
          "window update build");
    CHECK(anhttp2_frame_build_ping(false, 0x0102030405060708ULL, pframe,
                                   sizeof(pframe), &pn) == ANHTTP2_OK,
          "ping build conn");
    uint8_t streambuf[512];
    size_t off = 0;
    memcpy(streambuf + off, preface, 24); off += 24;
    memcpy(streambuf + off, sframe, sn); off += sn;
    memcpy(streambuf + off, hframe, hn); off += hn;
    memcpy(streambuf + off, dframe, dn); off += dn;
    memcpy(streambuf + off, wframe, wn); off += wn;
    memcpy(streambuf + off, pframe, pn); off += pn;
    anhttp2_conn conn = anhttp2_conn_new(1, 16384, 65536, 100, 65535);
    CHECK(conn > 0, "conn new");
    uint64_t consumed = 0xDEAD, errcode = 0xDEAD, evsid = 0xDEAD;
    int64_t cst = anhttp2_conn_feed(conn, streambuf, off, &consumed,
                                    &errcode, &evsid);
    CHECK(cst == ANHTTP2_FEED_OK && consumed == off && errcode == 0 &&
              evsid == 0, "conn feed ok");
    CHECK(anhttp2_conn_event_count(conn) == 5, "conn event count 5");
    CHECK(anhttp2_conn_event_type(conn, 0) == ANHTTP2_EV_SETTINGS &&
              anhttp2_conn_event_type(conn, 1) == ANHTTP2_EV_HEADERS &&
              anhttp2_conn_event_type(conn, 2) == ANHTTP2_EV_DATA &&
              anhttp2_conn_event_type(conn, 3) == ANHTTP2_EV_WINDOW_UPDATE &&
              anhttp2_conn_event_type(conn, 4) == ANHTTP2_EV_PING,
          "conn event types");
    CHECK(anhttp2_conn_event_stream(conn, 1) == 1 &&
              anhttp2_conn_event_flags(conn, 1) == 4 &&
              anhttp2_conn_event_header_count(conn, 1) == 4,
          "conn headers event fields");
    rc = anhttp2_conn_event_header_name(conn, 1, 0, out, sizeof(out), &n);
    CHECK(rc == ANHTTP2_OK && n == 7 && memcmp(out, ":method", 7) == 0 &&
              out[7] == 0, "conn header name copy");
    rc = anhttp2_conn_event_header_value(conn, 1, 0, out, 1, &n);
    CHECK(rc == ANHTTP2_ERR_BUFFER_TOO_SMALL && n == 3,
          "conn header value too small");
    rc = anhttp2_conn_event_header_value(conn, 1, 0, out, sizeof(out), &n);
    CHECK(rc == ANHTTP2_OK && n == 3 && memcmp(out, "GET", 3) == 0,
          "conn header value copy");
    rc = anhttp2_conn_event_header_value(conn, 1, 4, out, sizeof(out), &n);
    CHECK(rc == ANHTTP2_ERR_NO_HEADER && n == 0,
          "conn header index out of range");
    CHECK(anhttp2_conn_event_flags(conn, 2) == 1,
          "conn data END_STREAM flag");
    rc = anhttp2_conn_event_data(conn, 2, payload, sizeof(payload), &n);
    CHECK(rc == ANHTTP2_OK && n == 2 && memcmp(payload, "hi", 2) == 0,
          "conn event data copy");
    rc = anhttp2_conn_event_data(conn, 2, NULL, 0, &n);
    CHECK(rc == ANHTTP2_ERR_BUFFER_TOO_SMALL && n == 2,
          "conn event data size query");
    CHECK(anhttp2_conn_event_stream(conn, 3) == 0 &&
              anhttp2_conn_event_aux1(conn, 3) == 123,
          "conn window update event");
    CHECK(anhttp2_conn_event_ping_opaque(conn, 4) ==
              0x0102030405060708ULL,
          "conn ping event");
    CHECK(anhttp2_conn_stream_state(conn, 1) == ANHTTP2_ST_HALF_CLOSED_REMOTE,
          "conn stream state half closed remote");
    CHECK(anhttp2_conn_stream_state(conn, 9) == -1 &&
              anhttp2_conn_event_type(conn, 99) == -1 &&
              anhttp2_conn_event_stream(conn, 99) == 0,
          "conn invalid event/stream accessors");
    CHECK(anhttp2_conn_peer_window(conn, 0) == 65535 + 123,
          "conn peer window initial");
    CHECK(anhttp2_conn_window_update_local(conn, 0, 100) == ANHTTP2_OK &&
              anhttp2_conn_window_update_local(conn, 0, 0) ==
                  ANHTTP2_ERR_INVALID_ARGUMENT,
          "conn window update local");
    CHECK(anhttp2_conn_feed(conn, NULL, 3, NULL, NULL, NULL) ==
              ANHTTP2_ERR_INVALID_ARGUMENT,
          "conn feed NULL data");
    anhttp2_conn_free(conn);
    anhttp2_conn_free(0);
    CHECK(anhttp2_conn_new(2, 16384, 65536, 100, 65535) == 0,
          "conn invalid role");
    CHECK(anhttp2_conn_feed(0, NULL, 0, NULL, NULL, NULL) ==
              ANHTTP2_ERR_INVALID_ARGUMENT,
          "conn invalid feed handle");
    rc = anhttp2_conn_preface(NULL, 0, &n);
    CHECK(rc == ANHTTP2_ERR_BUFFER_TOO_SMALL && n == 24,
          "conn preface size query");
    uint8_t pfbuf[25];
    rc = anhttp2_conn_preface(pfbuf, sizeof(pfbuf), &n);
    CHECK(rc == ANHTTP2_OK && n == 24 && memcmp(pfbuf, preface, 24) == 0 &&
              pfbuf[24] == 0, "conn preface copy");

    CHECK(anhttp2_error_name(6, out, sizeof(out), &n) == ANHTTP2_OK &&
              n == 16 && memcmp(out, "FRAME_SIZE_ERROR", 16) == 0,
          "error name");
    CHECK(anhttp2_hpack_error_name(ANHTTP2_HPACK_ERR_TABLE_UPDATE, out,
                                   sizeof(out), &n) == ANHTTP2_OK &&
              n == 25 && memcmp(out, "invalid table size update", 25) == 0,
          "hpack error name");
    (void)part_ptr;
    printf("capi_c_smoke: %d checks PASS\n", checks);
    return 0;
}
