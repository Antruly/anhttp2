/* Differential oracle for HPACK decoding against nghttp2's public API. */
#include <nghttp2/nghttp2.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>

static int hexval(int c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

static unsigned char *hex_decode(const char *s, size_t *outlen) {
  size_t n = strlen(s);
  if (n == 1 && s[0] == '-') { *outlen = 0; return malloc(1); }
  unsigned char *out = malloc(n / 2 + 1);
  size_t k = 0;
  for (size_t i = 0; i + 1 < n; i += 2) {
    int a = hexval((unsigned char)s[i]), b = hexval((unsigned char)s[i + 1]);
    out[k++] = (unsigned char)((a << 4) | b);
  }
  *outlen = k;
  return out;
}

static void print_hex(const unsigned char *p, size_t n) {
  static const char *d = "0123456789abcdef";
  for (size_t i = 0; i < n; i++) {
    putchar(d[p[i] >> 4]);
    putchar(d[p[i] & 15]);
  }
}

static int inflate_block(nghttp2_hd_inflater *inf, const unsigned char *in,
                         size_t inlen, char *out, size_t outcap) {
  size_t off = 0;
  size_t outlen = 0;
  int failed = 0;
  out[0] = 0;
  for (;;) {
    nghttp2_nv nv;
    int flags = 0;
    nghttp2_ssize rv = nghttp2_hd_inflate_hd3(inf, &nv, &flags, in + off,
                                              inlen - off, 1);
    if (rv < 0) { failed = 1; break; }
    off += (size_t)rv;
    if (flags & NGHTTP2_HD_INFLATE_EMIT) {
      size_t need = 1 + 2 * (nv.namelen + nv.valuelen) + 1;
      if (outlen + need >= outcap) { failed = 1; break; }
      outlen += (size_t)sprintf(out + outlen, " ");
      for (size_t i = 0; i < nv.namelen; i++) {
        static const char *d = "0123456789abcdef";
        out[outlen++] = d[nv.name[i] >> 4];
        out[outlen++] = d[nv.name[i] & 15];
      }
      out[outlen++] = ',';
      for (size_t i = 0; i < nv.valuelen; i++) {
        static const char *d = "0123456789abcdef";
        out[outlen++] = d[nv.value[i] >> 4];
        out[outlen++] = d[nv.value[i] & 15];
      }
      out[outlen] = 0;
    }
    if (flags & NGHTTP2_HD_INFLATE_FINAL) {
      nghttp2_hd_inflate_end_headers(inf);
      break;
    }
    if (rv == 0 && off >= inlen) { failed = 1; break; }
  }
  return failed;
}

int main(void) {
  char *line = NULL;
  size_t cap = 0;
  ssize_t n;
  while ((n = getline(&line, &cap, stdin)) >= 0) {
    while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r')) line[--n] = 0;
    if (n == 0) continue;
    char *toks[4096];
    int nt = 0;
    char *save = NULL;
    for (char *t = strtok_r(line, " \t", &save); t && nt < 4096;
         t = strtok_r(NULL, " \t", &save)) toks[nt++] = t;
    if (nt < 3) { printf("BADLINE\n"); continue; }
    size_t mt = strtoull(toks[0], NULL, 10);
    size_t ml = strtoull(toks[1], NULL, 10);
    size_t nb = strtoull(toks[2], NULL, 10);
    nghttp2_hd_inflater *inf = NULL;
    if (nghttp2_hd_inflate_new(&inf) != 0) { printf("OOM\n"); continue; }
    if (mt != 4096) {
      nghttp2_hd_inflate_change_table_size(inf, mt);
    }
    int err = 0;
    for (size_t bi = 0; bi < nb && !err; bi++) {
      if ((int)bi + 3 >= nt) { printf("BADLINE\n"); err = 1; break; }
      size_t blen = 0;
      unsigned char *blk = hex_decode(toks[3 + bi], &blen);
      char buf[1 << 20];
      int failed = inflate_block(inf, blk, blen, buf, sizeof(buf));
      free(blk);
      if (failed) {
        printf("ERR %zu 0\n", bi);
        err = 1;
        break;
      }
      /* count headers in buf */
      int hc = 0;
      size_t sum = 0;
      for (char *p = buf; *p; ) {
        while (*p == ' ') p++;
        if (!*p) break;
        char *comma = strchr(p, ',');
        char *end = comma;
        while (*end && *end != ' ') end++;
        size_t nl = (size_t)(comma - p) / 2;
        size_t vl = (size_t)(end - comma - 1) / 2;
        sum += nl + vl + 32;
        hc++;
        p = end;
      }
      if (sum > ml) { printf("ERR %zu 6\n", bi); err = 1; break; }
      printf("B %zu %d%s\n", bi, hc, buf);
      printf("Z %zu\n", nghttp2_hd_inflate_get_dynamic_table_size(inf));
    }
    if (!err) printf("OK\n");
    nghttp2_hd_inflate_del(inf);
  }
  free(line);
  return 0;
}
