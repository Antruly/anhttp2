/* hidi benchmark binary: hpacklib (hpack::decoder/encoder/huffman_decode)
 * and hidi h2protocol frame parsing (frame_header::parse, settings_frame,
 * rst_stream, ping_frame, goaway_frame, window_update_frame). */
#include <hpack/hpack.hpp>
#include <hidi/h2protocol.hpp>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

static uint64_t now_ns() {
  using namespace std::chrono;
  return (uint64_t)duration_cast<nanoseconds>(
      steady_clock::now().time_since_epoch()).count();
}
static volatile uint64_t sink;
static uint32_t rd32(const unsigned char *p) {
  uint32_t v;
  std::memcpy(&v, p, 4);
  return v;
}
static uint64_t xor_buf(const unsigned char *p, size_t n) {
  uint64_t acc = 0;
  size_t i = 0;
  for (; i + 8 <= n; i += 8) {
    uint64_t v;
    std::memcpy(&v, p + i, 8);
    acc ^= v;
  }
  for (; i < n; i++) acc ^= ((uint64_t)p[i]) << ((i & 7) * 8);
  return acc;
}

static uint64_t bench_hpack_decode(const unsigned char *blk, size_t blen, uint64_t iters) {
  uint64_t chk = 0;
  for (uint64_t it = 0; it < iters; it++) {
    hpack::decoder dec(4096);
    const hpack::byte_t *in = blk;
    const hpack::byte_t *e = in + blen;
    size_t hc = 0;
    while (in != e) {
      hpack::header_view hv;
      dec.decode_header(in, e, hv);
      if (hv) {
        hc++;
        chk ^= hv.name.str().size() + hv.value.str().size();
      }
    }
    chk ^= hc;
  }
  sink = chk;
  return chk;
}

static uint64_t bench_hpack_encode(const unsigned char *payload, size_t plen, uint64_t iters) {
  uint32_t mt = rd32(payload);
  uint32_t nh = rd32(payload + 4);
  std::vector<std::pair<std::string_view, std::string_view>> hdrs;
  hdrs.reserve(nh);
  size_t pos = 8;
  for (uint32_t i = 0; i < nh; i++) {
    uint32_t nl = rd32(payload + pos); pos += 4;
    std::string_view n((const char *)payload + pos, nl); pos += nl;
    uint32_t vl = rd32(payload + pos); pos += 4;
    std::string_view v((const char *)payload + pos, vl); pos += vl;
    hdrs.emplace_back(n, v);
  }
  (void)plen;
  hpack::encoder enc(mt);
  std::vector<uint8_t> out;
  out.reserve(16384);
  uint64_t chk = 0;
  for (uint64_t it = 0; it < iters; it++) {
    out.clear();
    hpack::encode_headers_block<true, true>(enc, hdrs, std::back_inserter(out));
    chk ^= out.size();
  }
  sink = chk;
  return chk;
}

static uint64_t bench_huffman(const unsigned char *raw, size_t len, uint64_t iters) {
  static char out[32768];
  uint64_t chk = 0;
  for (uint64_t it = 0; it < iters; it++) {
    char *end = hpack::huffman_decode(raw, len, out);
    chk ^= (uint64_t)(end - out);
  }
  sink = chk;
  return chk;
}

static uint64_t parse_small_frame(const unsigned char *p, size_t len) {
  hidi::frame_header h = hidi::frame_header::parse(
      std::span<const hpack::byte_t>(p, 9));
  std::span<const hpack::byte_t> payload(p + 9, h.length);
  uint64_t r = (uint64_t)(unsigned)h.type ^ (uint64_t)h.streamid ^ (uint64_t)h.length;
  try {
    switch (h.type) {
    case hidi::frame_e::DATA:
      break;
    case hidi::frame_e::RST_STREAM: {
      auto f = hidi::rst_stream::parse(h, payload);
      r ^= (uint32_t)f.error_code;
      break;
    }
    case hidi::frame_e::SETTINGS:
      hidi::settings_frame::parse(h, payload, [&](hidi::setting_t s) {
        r ^= ((uint64_t)s.identifier << 32) ^ s.value;
      });
      break;
    case hidi::frame_e::PING: {
      auto f = hidi::ping_frame::parse(h, payload);
      uint64_t od;
      std::memcpy(&od, f.data, 8);
      r ^= od;
      break;
    }
    case hidi::frame_e::GOAWAY: {
      auto f = hidi::goaway_frame::parse(h, payload);
      r ^= ((uint64_t)f.error_code << 32) ^ f.last_streamid;
      break;
    }
    case hidi::frame_e::WINDOW_UPDATE: {
      auto f = hidi::window_update_frame::parse(h, payload);
      r ^= f.window_size_increment;
      break;
    }
    default:
      break;
    }
  } catch (...) {
    r ^= 0x9e3779b9u;
  }
  (void)len;
  return r;
}

static uint64_t bench_frames_small(const unsigned char *payload, size_t plen, uint64_t *out_iters) {
  uint32_t nf = rd32(payload);
  size_t pos = 4;
  std::vector<const unsigned char *> frames(nf);
  std::vector<uint32_t> flens(nf);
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
  for (uint64_t p = 0; p < passes; p++)
    for (uint32_t i = 0; i < nf; i++) chk ^= parse_small_frame(frames[i], flens[i]);
  uint64_t t1 = now_ns();
  sink = chk;
  *out_iters = passes * nf;
  return t1 - t0;
}

static uint64_t bench_data16k(const unsigned char *frame, size_t len, uint64_t iters) {
  uint64_t chk = 0;
  for (int w = 0; w < 20; w++) {
    auto h = hidi::frame_header::parse(std::span<const hpack::byte_t>(frame, 9));
    chk ^= xor_buf(frame + 9, h.length);
  }
  uint64_t t0 = now_ns();
  for (uint64_t i = 0; i < iters; i++) {
    auto h = hidi::frame_header::parse(std::span<const hpack::byte_t>(frame, 9));
    chk ^= xor_buf(frame + 9, h.length);
  }
  uint64_t t1 = now_ns();
  sink = chk;
  (void)len;
  return t1 - t0;
}

static uint64_t bench_conn_stream(const unsigned char *stream, size_t len,
                                  uint64_t passes, int consume_hdrs) {
  uint64_t chk = 0;
  auto run_pass = [&]() {
    size_t pos = 0;
    if (len >= 24 && std::memcmp(stream, "PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n", 24) == 0)
      pos = 24;
    hpack::decoder dec(4096);
    std::vector<uint8_t> hblock;
    uint64_t blocks = 0;
    while (pos + 9 <= len) {
      auto h = hidi::frame_header::parse(
          std::span<const hpack::byte_t>(stream + pos, 9));
      const unsigned char *pl = stream + pos + 9;
      pos += 9 + h.length;
      if (h.type == hidi::frame_e::HEADERS) {
        hblock.assign(pl, pl + h.length);
        if (h.flags & hidi::flags::END_HEADERS) {
          blocks++;
          const hpack::byte_t *in = hblock.data();
          const hpack::byte_t *e = in + hblock.size();
          size_t hc = 0;
          while (in != e) {
            hpack::header_view hv;
            dec.decode_header(in, e, hv);
            if (hv) {
              hc++;
              if (consume_hdrs) chk ^= hv.name.str().size();
            }
          }
          chk ^= hc;
        }
      } else if (h.type == hidi::frame_e::CONTINUATION) {
        hblock.insert(hblock.end(), pl, pl + h.length);
        if (h.flags & hidi::flags::END_HEADERS) {
          blocks++;
          const hpack::byte_t *in = hblock.data();
          const hpack::byte_t *e = in + hblock.size();
          size_t hc = 0;
          while (in != e) {
            hpack::header_view hv;
            dec.decode_header(in, e, hv);
            if (hv) {
              hc++;
              if (consume_hdrs) chk ^= hv.name.str().size();
            }
          }
          chk ^= hc;
          hblock.clear();
        }
      } else if (h.type == hidi::frame_e::DATA) {
        chk ^= h.length;
        if (h.length) std::memcpy(&chk, &chk, sizeof(chk)); // touch nothing else
      } else if (h.type == hidi::frame_e::SETTINGS) {
        hidi::settings_frame::parse(h, std::span<const hpack::byte_t>(pl, h.length),
                                    [](hidi::setting_t) {});
      }
    }
    return blocks;
  };
  for (int w = 0; w < 2; w++) run_pass();
  uint64_t t0 = now_ns();
  for (uint64_t p = 0; p < passes; p++) run_pass();
  uint64_t t1 = now_ns();
  sink = chk;
  return t1 - t0;
}

int main(int argc, char **argv) {
  if (argc < 2) return 2;
  FILE *f = fopen(argv[1], "rb");
  if (!f) return 2;
  fseek(f, 0, SEEK_END);
  long sz = ftell(f);
  fseek(f, 0, SEEK_SET);
  std::vector<unsigned char> data((size_t)sz);
  if (fread(data.data(), 1, data.size(), f) != data.size()) return 2;
  fclose(f);
  size_t pos = 4;
  uint32_t count = rd32(data.data());
  for (uint32_t idx = 0; idx < count; idx++) {
    uint8_t kind = data[pos++];
    uint32_t len = rd32(data.data() + pos); pos += 4;
    const unsigned char *payload = data.data() + pos; pos += len;
    uint64_t ns = 0, iters = 0;
    if (kind == 0) {
      iters = 10000;
      uint64_t t0 = now_ns();
      bench_hpack_decode(payload, len, iters);
      ns = now_ns() - t0;
    } else if (kind == 1) {
      iters = 10000;
      uint64_t t0 = now_ns();
      bench_hpack_encode(payload, len, iters);
      ns = now_ns() - t0;
    } else if (kind == 2) {
      iters = 2000;
      uint64_t t0 = now_ns();
      bench_huffman(payload, len, iters);
      ns = now_ns() - t0;
    } else if (kind == 3) {
      ns = bench_frames_small(payload, len, &iters);
    } else if (kind == 4) {
      iters = 500;
      uint64_t t0 = now_ns();
      bench_data16k(payload, len, iters);
      ns = now_ns() - t0;
    } else if (kind == 5) {
      iters = 4 * 1000;
      uint64_t t0 = now_ns();
      bench_conn_stream(payload, len, 4, 0);
      ns = now_ns() - t0;
    } else {
      iters = 30 * 20;
      uint64_t t0 = now_ns();
      bench_conn_stream(payload, len, 30, 1);
      ns = now_ns() - t0;
    }
    printf("entry %u iters %llu ns %llu\n", idx, (unsigned long long)iters,
           (unsigned long long)ns);
  }
  return 0;
}
