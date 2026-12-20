/* Generate HPACK blocks with nghttp2's deflater for benchmark bundles.
 * Reads lines: "<max_table> <nh> <name_hex> <val_hex> ...".
 * With no arguments each line uses a fresh deflater; with "seq" one
 * deflater is kept across lines (so dynamic table references accumulate).
 */
#include <nghttp2/nghttp2.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int hv(int c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return 0;
}
static unsigned char *dec_hex(const char *s, size_t *n) {
  size_t l = strlen(s);
  if (l == 1 && s[0] == '-') { *n = 0; return malloc(1); }
  unsigned char *o = malloc(l / 2 + 1);
  size_t k = 0;
  for (size_t i = 0; i + 1 < l; i += 2) o[k++] = (unsigned char)((hv(s[i]) << 4) | hv(s[i+1]));
  *n = k;
  return o;
}
int main(int argc, char **argv) {
  int seq = argc > 1 && strcmp(argv[1], "seq") == 0;
  nghttp2_hd_deflater *def = NULL;
  size_t last_mt = 0;
  char *line = NULL; size_t cap = 0; ssize_t len;
  while ((len = getline(&line, &cap, stdin)) >= 0) {
    while (len > 0 && (line[len-1] == '\n' || line[len-1] == '\r')) line[--len] = 0;
    if (len == 0) continue;
    char *save = NULL;
    char *t = strtok_r(line, " \t", &save);
    if (!t) continue;
    size_t mt = strtoull(t, NULL, 10);
    t = strtok_r(NULL, " \t", &save);
    size_t nh = strtoull(t, NULL, 10);
    nghttp2_nv *nva = calloc(nh ? nh : 1, sizeof(*nva));
    unsigned char **bufs = calloc(nh * 2 + 1, sizeof(*bufs));
    size_t nb = 0;
    for (size_t i = 0; i < nh; i++) {
      char *ns = strtok_r(NULL, " \t", &save);
      char *vs = strtok_r(NULL, " \t", &save);
      size_t nl, vl;
      unsigned char *nv = dec_hex(ns, &nl);
      unsigned char *vv = dec_hex(vs, &vl);
      bufs[nb++] = nv; bufs[nb++] = vv;
      nva[i].name = nv; nva[i].namelen = nl;
      nva[i].value = vv; nva[i].valuelen = vl; nva[i].flags = 0;
    }
    if (!seq || !def) {
      if (def) nghttp2_hd_deflate_del(def);
      nghttp2_hd_deflate_new(&def, mt);
      last_mt = mt;
    } else if (mt != last_mt) {
      nghttp2_hd_deflate_del(def);
      nghttp2_hd_deflate_new(&def, mt);
      last_mt = mt;
    }
    size_t bound = nghttp2_hd_deflate_bound(def, nva, nh);
    unsigned char *out = malloc(bound + 16);
    nghttp2_ssize rv = nghttp2_hd_deflate_hd(def, out, bound, nva, nh);
    if (rv < 0) { printf("ERR\n"); }
    else {
      printf("OK ");
      for (nghttp2_ssize i = 0; i < rv; i++) printf("%02x", out[i]);
      printf("\n");
    }
    free(out);
    for (size_t i = 0; i < nb; i++) free(bufs[i]);
    free(bufs); free(nva);
  }
  if (def) nghttp2_hd_deflate_del(def);
  free(line);
  return 0;
}
