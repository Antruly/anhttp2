/* nghttp2 benchmark binary: same bundle and operations as bench_anhttp2.anl
 * and bench_hidi.cpp.  HPACK decode/encode use the public inflater/deflater
 * API; frame workloads use the unpack helpers from lib/nghttp2_frame.h and
 * lib/nghttp2_hd_huffman.h. */
#include <nghttp2/nghttp2.h>
#include "nghttp2_frame.h"
#include "nghttp2_hd_huffman.h"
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
static volatile uint64_t sink;
static uint32_t rd32(const unsigned char *p) {
  uint32_t v;
  memcpy(&v, p, 4);
  return v;
}
static uint64_t xor_buf(const unsigned char *p, size_t n) {
  uint64_t acc = 0;
  size_t i = 0;
  for (; i + 8 <= n; i += 8) {
    uint64_t v;
    memcpy(&v, p + i, 8);
    acc ^= v;
  }
  for (; i < n; i++) acc ^= ((uint64_t)p[i]) << ((i & 7) * 8);
  return acc;
}

static uint64_t bench_hpack_decode(const unsigned char *blk, size_t blen, uint64_t iters) {
  uint64_t chk = 0;
  for (uint64_t i = 0; i < iters; i++) {
    nghttp2_hd_inflater *inf = NULL;
    if (nghttp2_hd_inflate_new(&inf) != 0) exit(3);
    size_t off = 0;
    size_t hc = 0;
    for (;;) {
      nghttp2_nv nv;
      int flags = 0;
      nghttp2_ssize rv = nghttp2_hd_inflate_hd3(inf, &nv, &flags, blk + off, blen - off, 1);
      if (rv < 0) break;
      off += (size_t)rv;
      if (flags & NGHTTP2_HD_INFLATE_EMIT) {
        hc++;
        chk ^= nv.namelen + nv.valuelen;
      }
      if (flags & NGHTTP2_HD_INFLATE_FINAL) {
        nghttp2_hd_inflate_end_headers(inf);
        break;
      }
      if (rv == 0 && off >= blen) break;
    }
    chk ^= hc;
    nghttp2_hd_inflate_del(inf);
  }
  sink = chk;
  return chk;
}

static uint64_t bench_hpack_encode(const unsigned char *payload, size_t plen, uint64_t iters) {
  uint32_t mt = rd32(payload);
  uint32_t nh = rd32(payload + 4);
  nghttp2_nv *nva = calloc(nh ? nh : 1, sizeof(*nva));
  size_t pos = 8;
  for (uint32_t i = 0; i < nh; i++) {
    uint32_t nl = rd32(payload + pos); pos += 4;
    nva[i].name = (uint8_t *)(uintptr_t)(payload + pos); nva[i].namelen = nl; pos += nl;
    uint32_t vl = rd32(payload + pos); pos += 4;
    nva[i].value = (uint8_t *)(uintptr_t)(payload + pos); nva[i].valuelen = vl; pos += vl;
    nva[i].flags = 0;
  }
  (void)plen;
  nghttp2_hd_deflater *def = NULL;
  if (nghttp2_hd_deflate_new(&def, mt) != 0) exit(3);
  size_t bound = nghttp2_hd_deflate_bound(def, nva, nh) + 64;
  unsigned char *out = malloc(bound);
  uint64_t chk = 0;
  for (uint64_t i = 0; i < iters; i++) {
    nghttp2_ssize rv = nghttp2_hd_deflate_hd2(def, out, bound, nva, nh);
    if (rv < 0) break;
    chk ^= (uint64_t)rv;
  }
  sink = chk;
  nghttp2_hd_deflate_del(def);
  free(out);
  free(nva);
  return chk;
}

static uint64_t bench_huffman(const unsigned char *raw, size_t len, uint64_t iters) {
  static unsigned char out[32768];
  uint64_t chk = 0;
  for (uint64_t i = 0; i < iters; i++) {
    nghttp2_hd_huff_decode_context ctx;
    nghttp2_hd_huff_decode_context_init(&ctx);
    nghttp2_buf buf;
    nghttp2_buf_wrap_init(&buf, out, sizeof(out));
    nghttp2_ssize n = nghttp2_hd_huff_decode(&ctx, &buf, raw, len, 1);
    if (n > 0) chk ^= (uint64_t)(buf.last - buf.begin);
  }
  sink = chk;
  return chk;
}

static uint64_t parse_small_frame(const unsigned char *p, size_t len) {
  nghttp2_frame_hd hd;
  nghttp2_frame_unpack_frame_hd(&hd, p);
  (void)len;
  uint64_t r = (uint64_t)hd.type ^ (uint64_t)hd.stream_id ^ (uint64_t)hd.length;
  switch (hd.type) {
  case 0: /* DATA (empty in workload) */
    break;
  case 3: {
    nghttp2_frame f;
    memset(&f, 0, sizeof(f));
    nghttp2_frame_unpack_rst_stream_payload(&f.rst_stream, p + 9);
    r ^= (uint64_t)f.rst_stream.error_code;
    break;
  }
  case 4: {
    size_t n = hd.length / 6;
    for (size_t i = 0; i < n; i++) {
      nghttp2_settings_entry iv;
      nghttp2_frame_unpack_settings_entry(&iv, p + 9 + i * 6);
      r ^= ((uint64_t)iv.settings_id << 32) ^ iv.value;
    }
    break;
  }
  case 6: {
    nghttp2_frame f;
    memset(&f, 0, sizeof(f));
    nghttp2_frame_unpack_ping_payload(&f.ping, p + 9);
    uint64_t od;
    memcpy(&od, f.ping.opaque_data, 8);
    r ^= od;
    break;
  }
  case 8: {
    nghttp2_frame f;
    memset(&f, 0, sizeof(f));
    nghttp2_frame_unpack_window_update_payload(&f.window_update, p + 9);
    r ^= f.window_update.window_size_increment;
    break;
  }
  default:
    break;
  }
  return r;
}

static uint64_t bench_frames_small(const unsigned char *payload, size_t plen, uint64_t *out_iters) {
  uint32_t nf = rd32(payload);
  size_t pos = 4;
  const unsigned char **frames = calloc(nf ? nf : 1, sizeof(*frames));
  uint32_t *flens = calloc(nf ? nf : 1, sizeof(*flens));
  for (uint32_t i = 0; i < nf; i++) {
    uint32_t fl = rd32(payload + pos); pos += 4;
    frames[i] = payload + pos; flens[i] = fl; pos += fl;
  }
  (void)plen;
  uint64_t chk = 0;
  for (int w = 0; w < 100; w++)
    for (uint32_t i = 0; i < nf; i++) chk ^= parse_small_frame(frames[i], flens[i]);
  uint64_t passes = 200;
  uint64_t t0 = now_ns();
  for (uint64_t p = 0; p < passes; p++) {
    for (uint32_t i = 0; i < nf; i++) chk ^= parse_small_frame(frames[i], flens[i]);
  }
  uint64_t t1 = now_ns();
  sink = chk;
  *out_iters = passes * nf;
  free(frames);
  free(flens);
  return t1 - t0;
}

static uint64_t bench_data16k(const unsigned char *frame, size_t len, uint64_t iters) {
  uint64_t chk = 0;
  for (int w = 0; w < 20; w++) {
    nghttp2_frame_hd hd;
    nghttp2_frame_unpack_frame_hd(&hd, frame);
    chk ^= xor_buf(frame + 9, hd.length);
  }
  uint64_t t0 = now_ns();
  for (uint64_t i = 0; i < iters; i++) {
    nghttp2_frame_hd hd;
    nghttp2_frame_unpack_frame_hd(&hd, frame);
    chk ^= xor_buf(frame + 9, hd.length);
  }
  uint64_t t1 = now_ns();
  sink = chk;
  (void)len;
  return t1 - t0;
}

struct conn_ctx {
  uint64_t chk;
  uint64_t headers;
  uint64_t data_bytes;
};

static int on_header_cb(nghttp2_session *s, const nghttp2_frame *frame,
                        const uint8_t *name, size_t namelen,
                        const uint8_t *value, size_t valuelen,
                        uint8_t flags, void *user_data) {
  (void)s; (void)frame; (void)name; (void)value; (void)flags;
  struct conn_ctx *c = user_data;
  c->chk ^= namelen + valuelen;
  return 0;
}
static int on_frame_recv_cb(nghttp2_session *s, const nghttp2_frame *frame, void *user_data) {
  (void)s;
  struct conn_ctx *c = user_data;
  if (frame->hd.type == NGHTTP2_HEADERS) {
    c->headers++;
    c->chk ^= frame->hd.stream_id;
  } else if (frame->hd.type == NGHTTP2_DATA) {
    c->data_bytes += frame->hd.length;
  }
  return 0;
}
static int on_data_chunk_recv_cb(nghttp2_session *s, uint8_t flags, int32_t stream_id,
                                 const uint8_t *data, size_t len, void *user_data) {
  (void)s; (void)flags; (void)stream_id; (void)data;
  struct conn_ctx *c = user_data;
  c->chk ^= len;
  return 0;
}

static uint64_t bench_conn_stream(const unsigned char *stream, size_t len,
                                  uint64_t passes, int consume_hdrs) {
  nghttp2_session_callbacks *cb = NULL;
  nghttp2_session_callbacks_new(&cb);
  nghttp2_session_callbacks_set_on_header_callback(cb, on_header_cb);
  nghttp2_session_callbacks_set_on_frame_recv_callback(cb, on_frame_recv_cb);
  nghttp2_session_callbacks_set_on_data_chunk_recv_callback(cb, on_data_chunk_recv_cb);
  struct conn_ctx c0 = {0, 0, 0};
  for (int w = 0; w < 2; w++) {
    nghttp2_session *sess = NULL;
    nghttp2_session_server_new(&sess, cb, &c0);
    nghttp2_ssize r = nghttp2_session_mem_recv(sess, stream, len);
    (void)r;
    nghttp2_session_del(sess);
  }
  struct conn_ctx c = {0, 0, 0};
  uint64_t t0 = now_ns();
  for (uint64_t p = 0; p < passes; p++) {
    nghttp2_session *sess = NULL;
    nghttp2_session_server_new(&sess, cb, &c);
    nghttp2_ssize r = nghttp2_session_mem_recv(sess, stream, len);
    (void)r;
    nghttp2_session_del(sess);
  }
  uint64_t t1 = now_ns();
  sink = c.chk ^ c.headers ^ c.data_bytes ^ (uint64_t)consume_hdrs;
  nghttp2_session_callbacks_del(cb);
  return t1 - t0;
}

int main(int argc, char **argv) {
  if (argc < 2) return 2;
  FILE *f = fopen(argv[1], "rb");
  if (!f) return 2;
  fseek(f, 0, SEEK_END); long sz = ftell(f); fseek(f, 0, SEEK_SET);
  unsigned char *data = malloc((size_t)sz);
  if (fread(data, 1, (size_t)sz, f) != (size_t)sz) return 2;
  fclose(f);
  size_t pos = 4;
  uint32_t count = rd32(data);
  for (uint32_t idx = 0; idx < count; idx++) {
    uint8_t kind = data[pos++];
    uint32_t len = rd32(data + pos); pos += 4;
    const unsigned char *payload = data + pos; pos += len;
    uint64_t ns = 0, iters = 0;
    if (kind == 0) {
      iters = 10000;
      uint64_t chk = 0;
      uint64_t t0 = now_ns();
      for (uint64_t i = 0; i < iters; i++) {
        nghttp2_hd_inflater *inf = NULL;
        nghttp2_hd_inflate_new(&inf);
        size_t off = 0, hc = 0;
        for (;;) {
          nghttp2_nv nv; int fl = 0;
          nghttp2_ssize rv = nghttp2_hd_inflate_hd3(inf, &nv, &fl, payload + off, len - off, 1);
          if (rv < 0) break;
          off += (size_t)rv;
          if (fl & NGHTTP2_HD_INFLATE_EMIT) hc++, chk ^= nv.namelen + nv.valuelen;
          if (fl & NGHTTP2_HD_INFLATE_FINAL) { nghttp2_hd_inflate_end_headers(inf); break; }
          if (rv == 0 && off >= len) break;
        }
        chk ^= hc;
        nghttp2_hd_inflate_del(inf);
      }
      uint64_t t1 = now_ns();
      ns = t1 - t0;
      sink = chk;
    } else if (kind == 1) {
      iters = 10000;
      uint64_t t0 = now_ns();
      bench_hpack_encode(payload, len, iters);
      uint64_t t1 = now_ns();
      ns = t1 - t0;
    } else if (kind == 2) {
      iters = 2000;
      uint64_t t0 = now_ns();
      bench_huffman(payload, len, iters);
      uint64_t t1 = now_ns();
      ns = t1 - t0;
    } else if (kind == 3) {
      ns = bench_frames_small(payload, len, &iters);
    } else if (kind == 4) {
      iters = 500;
      uint64_t t0 = now_ns();
      bench_data16k(payload, len, iters);
      uint64_t t1 = now_ns();
      ns = t1 - t0;
    } else if (kind == 5) {
      uint64_t passes = 4;
      iters = passes * 1000;
      uint64_t t0 = now_ns();
      bench_conn_stream(payload, len, passes, 0);
      uint64_t t1 = now_ns();
      ns = t1 - t0;
    } else {
      uint64_t passes = 30;
      iters = passes * 20;
      uint64_t t0 = now_ns();
      bench_conn_stream(payload, len, passes, 1);
      uint64_t t1 = now_ns();
      ns = t1 - t0;
    }
    printf("entry %u iters %llu ns %llu\n", idx, (unsigned long long)iters, (unsigned long long)ns);
  }
  free(data);
  return 0;
}
