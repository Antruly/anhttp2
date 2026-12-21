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
