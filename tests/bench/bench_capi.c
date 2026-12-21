/* C ABI microbenchmark for anhttp2 (not an HttpArena end-to-end result).
 *
 * Consumes tests/bench/messages.bin (the same bundle as the five-column
 * benchmark) and measures C ABI calls:
 *   - HPACK decode (full: new decoder + decode + header copies + free;
 *     reuse: one persistent decoder + decode + header copies + free result)
 *   - HPACK encode (persistent encoder, prebuilt anhttp2_header array,
 *     large caller buffer so the C ABI takes its direct encode path)
 *   - frame parse small (per frame)
 *   - frame build small (per built frame)
 *   - data 16k parse (parse + handle/scalar accessors + free; the C ABI
 *     copies the 16 KB input internally) and parse+copy (also copies the
 *     16 KB data span through anhttp2_frame_data)
 *
 * All C ABI parse/decode calls copy inputs and allocate result handles;
 * header names/values are copied into caller buffers. The direct AnLang
 * benchmark in bench_anhttp2 is zero-copy. See docs/C_API.md.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "anhttp2.h"

static volatile uint64_t g_sink;

static uint32_t rd32(const unsigned char *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t mono_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

typedef struct {
    uint8_t kind;
    uint32_t len;
    const uint8_t *data;
} entry_t;

typedef struct {
    uint8_t *buf;
    uint32_t count;
    entry_t *entries;
} bundle_t;

static int load_bundle(const char *path, bundle_t *b) {
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (sz < 4) { fclose(f); return 0; }
    b->buf = (uint8_t *)malloc((size_t)sz);
    if (!b->buf) { fclose(f); return 0; }
    if (fread(b->buf, 1, (size_t)sz, f) != (size_t)sz) {
        free(b->buf); fclose(f); return 0;
    }
    fclose(f);
    b->count = rd32(b->buf);
    b->entries = (entry_t *)calloc(b->count ? b->count : 1, sizeof(entry_t));
    if (!b->entries) { free(b->buf); return 0; }
    size_t pos = 4;
    for (uint32_t i = 0; i < b->count; i++) {
        if (pos + 5 > (size_t)sz) return 0;
        b->entries[i].kind = b->buf[pos];
        b->entries[i].len = rd32(b->buf + pos + 1);
        pos += 5;
        if (pos + b->entries[i].len > (size_t)sz) return 0;
        b->entries[i].data = b->buf + pos;
        pos += b->entries[i].len;
    }
    return 1;
}

static void free_bundle(bundle_t *b) {
    free(b->entries);
    free(b->buf);
}

static uint64_t scratch_xor(uint64_t h, const uint8_t *p, size_t n) {
    for (size_t i = 0; i < n; i++) {
        h ^= p[i];
        h *= 1099511628211ULL;
    }
    return h;
}

/* ---- measured helpers (toggle-collect targets) ---------------------- */

__attribute__((noinline))
static uint64_t run_decode_full(const uint8_t *block, size_t len) {
    anhttp2_hpack_decoder dec = anhttp2_hpack_decoder_new(4096);
    uint64_t chk = 0;
    if (dec > 0) {
        anhttp2_hpack_decoder_set_max_header_list_size(dec, 65536);
        anhttp2_hpack_result r = anhttp2_hpack_decode_block(dec, block, len);
        if (r > 0) {
            chk ^= (uint64_t)anhttp2_hpack_result_status(r);
            uint64_t hc = anhttp2_hpack_result_header_count(r);
            chk ^= hc;
            uint8_t tmp[4096];
            size_t n = 0;
            for (uint64_t j = 0; j < hc; j++) {
                int64_t rc = anhttp2_hpack_result_header_name(
                    r, (size_t)j, tmp, sizeof(tmp), &n);
                if (rc == ANHTTP2_OK) chk = scratch_xor(chk, tmp, n);
                rc = anhttp2_hpack_result_header_value(
                    r, (size_t)j, tmp, sizeof(tmp), &n);
                if (rc == ANHTTP2_OK) chk = scratch_xor(chk, tmp, n);
            }
            anhttp2_hpack_result_free(r);
        }
        anhttp2_hpack_decoder_free(dec);
    }
    return chk;
}

__attribute__((noinline))
static uint64_t run_decode_reuse(anhttp2_hpack_decoder dec,
                                 const uint8_t *block, size_t len) {
    anhttp2_hpack_result r = anhttp2_hpack_decode_block(dec, block, len);
    uint64_t chk = 0;
    if (r > 0) {
        chk ^= (uint64_t)anhttp2_hpack_result_status(r);
        uint64_t hc = anhttp2_hpack_result_header_count(r);
        chk ^= hc;
        uint8_t tmp[4096];
        size_t n = 0;
        for (uint64_t j = 0; j < hc; j++) {
            int64_t rc = anhttp2_hpack_result_header_name(
                r, (size_t)j, tmp, sizeof(tmp), &n);
            if (rc == ANHTTP2_OK) chk = scratch_xor(chk, tmp, n);
            rc = anhttp2_hpack_result_header_value(
                r, (size_t)j, tmp, sizeof(tmp), &n);
            if (rc == ANHTTP2_OK) chk = scratch_xor(chk, tmp, n);
        }
        anhttp2_hpack_result_free(r);
    }
    return chk;
}

__attribute__((noinline))
static uint64_t run_encode(anhttp2_hpack_encoder enc,
                           const anhttp2_header *hdrs, size_t count,
                           uint8_t *out, size_t cap) {
    size_t n = 0;
    int64_t rc = anhttp2_hpack_encode_headers(enc, hdrs, count, out, cap, &n);
    uint64_t chk = (uint64_t)rc ^ ((uint64_t)n << 1);
    if (rc == ANHTTP2_OK && n > 0) chk ^= out[0];
    return chk;
}

__attribute__((noinline))
static uint64_t run_parse_small(const uint32_t *offs, const uint32_t *lens,
                                const uint8_t *payload, uint64_t nf) {
    uint64_t chk = 0;
    for (uint64_t k = 0; k < nf; k++) {
        anhttp2_frame_result r = anhttp2_frame_parse(
            payload + offs[k], lens[k], 16384, 1);
        if (r > 0) {
            chk ^= (uint64_t)anhttp2_frame_status(r);
            chk ^= anhttp2_frame_type(r);
            chk ^= anhttp2_frame_stream_id(r);
            anhttp2_frame_result_free(r);
        }
    }
    return chk;
}

__attribute__((noinline))
static uint64_t run_build_small(uint64_t nf, uint8_t *out, size_t cap) {
    static const uint8_t settings[18] = {
        0, 3, 0, 0, 0, 100, 0, 4, 0, 0, 0xff, 0xff, 0, 5, 0, 0, 0x40, 0};
    static const uint8_t opaque8[8] = {1, 2, 3, 4, 5, 6, 7, 8};
    uint64_t chk = 0;
    for (uint64_t k = 0; k < nf; k++) {
        size_t n = 0;
        int64_t rc = ANHTTP2_ERR_INVALID_ARGUMENT;
        switch (k % 5) {
        case 0:
            rc = anhttp2_frame_build_settings(false, settings,
                                              sizeof(settings), 16384, 1, out,
                                              cap, &n);
            break;
        case 1:
            rc = anhttp2_frame_build_window_update(0, 1024, out, cap, &n);
            break;
        case 2:
            rc = anhttp2_frame_build_ping(false, 0x0102030405060708ULL, out,
                                          cap, &n);
            break;
        case 3:
            rc = anhttp2_frame_build_rst_stream(1, 8, out, cap, &n);
            break;
        default:
            rc = anhttp2_frame_build_data(1, true, false, 0, opaque8, 0, 16384,
                                          out, cap, &n);
            break;
        }
        chk ^= (uint64_t)rc ^ ((uint64_t)n << 2);
    }
    return chk;
}

__attribute__((noinline))
static uint64_t run_data_parse(const uint8_t *frame, size_t len) {
    anhttp2_frame_result r = anhttp2_frame_parse(frame, len, 16384, 1);
    uint64_t chk = 0;
    if (r > 0) {
        chk ^= (uint64_t)anhttp2_frame_status(r);
        chk ^= anhttp2_frame_data_len(r);
        anhttp2_frame_result_free(r);
    }
    return chk;
}

__attribute__((noinline))
static uint64_t run_data_parse_copy(const uint8_t *frame, size_t len,
                                    uint8_t *tmp) {
    anhttp2_frame_result r = anhttp2_frame_parse(frame, len, 16384, 1);
    uint64_t chk = 0;
    if (r > 0) {
        size_t n = 0;
        int64_t rc = anhttp2_frame_data(r, tmp, 16384, &n);
        chk ^= (uint64_t)rc ^ ((uint64_t)n << 3);
        if (rc == ANHTTP2_OK && n > 0) chk ^= tmp[0] ^ tmp[n - 1];
        anhttp2_frame_result_free(r);
    }
    return chk;
}

/* ---- setup helpers -------------------------------------------------- */

static int prepare_encode(const entry_t *e, anhttp2_header **out_hdrs,
                          size_t *out_count, uint64_t *out_mt) {
    const uint8_t *p = e->data;
    uint32_t mt = rd32(p);
    uint32_t nh = rd32(p + 4);
    anhttp2_header *hdrs = (anhttp2_header *)calloc(nh ? nh : 1,
                                                    sizeof(anhttp2_header));
    if (!hdrs) return 0;
    size_t pos = 8;
    for (uint32_t i = 0; i < nh; i++) {
        uint32_t nl = rd32(p + pos); pos += 4;
        hdrs[i].name = p + pos; hdrs[i].name_len = nl; pos += nl;
        uint32_t vl = rd32(p + pos); pos += 4;
        hdrs[i].value = p + pos; hdrs[i].value_len = vl; pos += vl;
        hdrs[i].flags = 0; hdrs[i].reserved = 0;
    }
    *out_hdrs = hdrs; *out_count = nh; *out_mt = mt;
    return 1;
}

static int prepare_offsets(const entry_t *e, uint32_t **out_offs,
                           uint32_t **out_lens, uint64_t *out_nf) {
    uint32_t nf = rd32(e->data);
    uint32_t *offs = (uint32_t *)calloc(nf ? nf : 1, sizeof(uint32_t));
    uint32_t *lens = (uint32_t *)calloc(nf ? nf : 1, sizeof(uint32_t));
    if (!offs || !lens) { free(offs); free(lens); return 0; }
    size_t pos = 4;
    for (uint32_t i = 0; i < nf; i++) {
        uint32_t fl = rd32(e->data + pos); pos += 4;
        offs[i] = (uint32_t)pos;
        lens[i] = fl;
        pos += fl;
    }
    *out_offs = offs; *out_lens = lens; *out_nf = nf;
    return 1;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: %s bundle [--only idx] [--mode mode] "
                        "[--iters N] [--warmup N]\n", argv[0]);
        return 2;
    }
    bundle_t b;
    if (!load_bundle(argv[1], &b)) {
        fprintf(stderr, "failed to load bundle %s\n", argv[1]);
        return 2;
    }
    int only = -1;
    const char *mode = "all";
    uint64_t iters = 0;
    uint64_t warmup = 0;
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "--only") && i + 1 < argc) only = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--mode") && i + 1 < argc) mode = argv[++i];
        else if (!strcmp(argv[i], "--iters") && i + 1 < argc)
            iters = strtoull(argv[++i], NULL, 10);
        else if (!strcmp(argv[i], "--warmup") && i + 1 < argc)
            warmup = strtoull(argv[++i], NULL, 10);
    }
    static uint8_t encode_buf[262144];
    static uint8_t copy_buf[16384];
    static uint8_t small_buf[512];

    int found = 0;
    for (uint32_t idx = 0; idx < b.count; idx++) {
        if (only >= 0 && (int)idx != only) continue;
        entry_t *e = &b.entries[idx];
        if (!strcmp(mode, "all") || !strcmp(mode, "decode_full") ||
            !strcmp(mode, "decode_reuse")) {
            if (e->kind != 0) continue;
            if (!strcmp(mode, "decode_reuse") || !strcmp(mode, "all")) {
                uint64_t n = iters ? iters : 5000;
                uint64_t w = iters ? warmup : 200;
                anhttp2_hpack_decoder dec = anhttp2_hpack_decoder_new(4096);
                if (dec <= 0) continue;
                anhttp2_hpack_decoder_set_max_header_list_size(dec, 65536);
                uint64_t chk = 0;
                for (uint64_t i = 0; i < w; i++)
                    chk ^= run_decode_reuse(dec, e->data, e->len);
                uint64_t t0 = mono_ns();
                for (uint64_t i = 0; i < n; i++)
                    chk ^= run_decode_reuse(dec, e->data, e->len);
                uint64_t t1 = mono_ns();
                anhttp2_hpack_decoder_free(dec);
                if (chk == 0xDEADBEEF) g_sink = chk;
                printf("entry %u mode decode_reuse ops %llu ns %llu\n", idx,
                       (unsigned long long)n, (unsigned long long)(t1 - t0));
                found++;
                if (!strcmp(mode, "decode_reuse")) continue;
            }
            if (!strcmp(mode, "decode_full") || !strcmp(mode, "all")) {
                uint64_t n = iters ? iters : 5000;
                uint64_t w = iters ? warmup : 200;
                uint64_t chk = 0;
                for (uint64_t i = 0; i < w; i++)
                    chk ^= run_decode_full(e->data, e->len);
                uint64_t t0 = mono_ns();
                for (uint64_t i = 0; i < n; i++)
                    chk ^= run_decode_full(e->data, e->len);
                uint64_t t1 = mono_ns();
                if (chk == 0xDEADBEEF) g_sink = chk;
                printf("entry %u mode decode_full ops %llu ns %llu\n", idx,
                       (unsigned long long)n, (unsigned long long)(t1 - t0));
                found++;
            }
        } else if (!strcmp(mode, "encode")) {
            if (e->kind != 1) continue;
            anhttp2_header *hdrs = NULL;
            size_t nh = 0;
            uint64_t mt = 0;
            if (!prepare_encode(e, &hdrs, &nh, &mt)) continue;
            anhttp2_hpack_encoder enc = anhttp2_hpack_encoder_new(mt);
            if (enc <= 0) { free(hdrs); continue; }
            uint64_t n = iters ? iters : 5000;
            uint64_t w = iters ? warmup : 200;
            uint64_t chk = 0;
            for (uint64_t i = 0; i < w; i++)
                chk ^= run_encode(enc, hdrs, nh, encode_buf,
                                  sizeof(encode_buf));
            uint64_t t0 = mono_ns();
            for (uint64_t i = 0; i < n; i++)
                chk ^= run_encode(enc, hdrs, nh, encode_buf,
                                  sizeof(encode_buf));
            uint64_t t1 = mono_ns();
            anhttp2_hpack_encoder_free(enc);
            free(hdrs);
            if (chk == 0xDEADBEEF) g_sink = chk;
            printf("entry %u mode encode ops %llu ns %llu\n", idx,
                   (unsigned long long)n, (unsigned long long)(t1 - t0));
            found++;
        } else if (!strcmp(mode, "parse_small") ||
                   !strcmp(mode, "build_small")) {
            if (e->kind != 3) continue;
            uint32_t *offs = NULL, *lens = NULL;
            uint64_t nf = 0;
            if (!prepare_offsets(e, &offs, &lens, &nf) || nf == 0) {
                free(offs); free(lens); continue;
            }
            uint64_t passes = iters ? iters : 300;
            uint64_t wp = iters ? warmup : 20;
            uint64_t chk = 0;
            uint64_t ops = 0;
            if (!strcmp(mode, "parse_small")) {
                for (uint64_t i = 0; i < wp; i++)
                    chk ^= run_parse_small(offs, lens, e->data, nf);
                uint64_t t0 = mono_ns();
                for (uint64_t i = 0; i < passes; i++)
                    chk ^= run_parse_small(offs, lens, e->data, nf);
                uint64_t t1 = mono_ns();
                ops = passes * nf;
                if (chk == 0xDEADBEEF) g_sink = chk;
                printf("entry %u mode parse_small ops %llu ns %llu\n", idx,
                       (unsigned long long)ops, (unsigned long long)(t1 - t0));
            } else {
                for (uint64_t i = 0; i < wp; i++)
                    chk ^= run_build_small(nf, small_buf, sizeof(small_buf));
                uint64_t t0 = mono_ns();
                for (uint64_t i = 0; i < passes; i++)
                    chk ^= run_build_small(nf, small_buf, sizeof(small_buf));
                uint64_t t1 = mono_ns();
                ops = passes * nf;
                if (chk == 0xDEADBEEF) g_sink = chk;
                printf("entry %u mode build_small ops %llu ns %llu\n", idx,
                       (unsigned long long)ops, (unsigned long long)(t1 - t0));
            }
            free(offs); free(lens);
            found++;
        } else if (!strcmp(mode, "data_parse") ||
                   !strcmp(mode, "data_parse_copy")) {
            if (e->kind != 4) continue;
            uint64_t n = iters ? iters : 1000;
            uint64_t w = iters ? warmup : 50;
            uint64_t chk = 0;
            if (!strcmp(mode, "data_parse")) {
                for (uint64_t i = 0; i < w; i++)
                    chk ^= run_data_parse(e->data, e->len);
                uint64_t t0 = mono_ns();
                for (uint64_t i = 0; i < n; i++)
                    chk ^= run_data_parse(e->data, e->len);
                uint64_t t1 = mono_ns();
                if (chk == 0xDEADBEEF) g_sink = chk;
                printf("entry %u mode data_parse ops %llu ns %llu\n", idx,
                       (unsigned long long)n, (unsigned long long)(t1 - t0));
            } else {
                for (uint64_t i = 0; i < w; i++)
                    chk ^= run_data_parse_copy(e->data, e->len, copy_buf);
                uint64_t t0 = mono_ns();
                for (uint64_t i = 0; i < n; i++)
                    chk ^= run_data_parse_copy(e->data, e->len, copy_buf);
                uint64_t t1 = mono_ns();
                if (chk == 0xDEADBEEF) g_sink = chk;
                printf("entry %u mode data_parse_copy ops %llu ns %llu\n", idx,
                       (unsigned long long)n, (unsigned long long)(t1 - t0));
            }
            found++;
        }
    }
    free_bundle(&b);
    if (!found && strcmp(mode, "all")) {
        fprintf(stderr, "no matching entry for --only %d --mode %s\n", only,
                mode);
        return 1;
    }
    return 0;
}
