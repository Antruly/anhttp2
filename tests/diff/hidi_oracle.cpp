#include <hpack/hpack.hpp>
#include <hidi/h2protocol.hpp>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

static int hexval(int c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

static std::vector<uint8_t> hex_decode(const std::string& s) {
  std::vector<uint8_t> out;
  if (s == "-") return out;
  for (size_t i = 0; i + 1 < s.size(); i += 2)
    out.push_back((uint8_t)((hexval((unsigned char)s[i]) << 4) |
                            hexval((unsigned char)s[i + 1])));
  return out;
}

static std::string hex_encode(const uint8_t* p, size_t n) {
  static const char* d = "0123456789abcdef";
  std::string s;
  s.reserve(n * 2);
  for (size_t i = 0; i < n; i++) {
    s.push_back(d[p[i] >> 4]);
    s.push_back(d[p[i] & 15]);
  }
  return s;
}
static std::string hex_encode(std::string_view v) {
  return hex_encode((const uint8_t*)v.data(), v.size());
}

static int run_hpack() {
  std::string line;
  while (std::getline(std::cin, line)) {
    while (!line.empty() && (line.back() == '\r')) line.pop_back();
    if (line.empty()) continue;
    std::istringstream is(line);
    std::vector<std::string> toks;
    std::string t;
    while (is >> t) toks.push_back(t);
    if (toks.size() < 3) { std::cout << "BADLINE\n"; continue; }
    size_t mt = std::stoull(toks[0]);
    size_t ml = std::stoull(toks[1]);
    size_t nb = std::stoull(toks[2]);
    hpack::decoder dec(mt);
    bool err = false;
    for (size_t bi = 0; bi < nb && !err; bi++) {
      if (bi + 3 >= toks.size()) { std::cout << "BADLINE\n"; err = true; break; }
      auto blk = hex_decode(toks[3 + bi]);
      std::vector<std::pair<std::string, std::string>> hdrs;
      bool failed = false;
      try {
        const hpack::byte_t* in = blk.data();
        auto e = in + blk.size();
        while (in != e) {
          hpack::header_view hv;
          dec.decode_header(in, e, hv);
          if (hv) hdrs.emplace_back(std::string(hv.name.str()), std::string(hv.value.str()));
        }
      } catch (...) {
        failed = true;
      }
      if (failed) {
        std::cout << "ERR " << bi << " 0\n";
        err = true;
        break;
      }
      size_t sum = 0;
      for (auto& kv : hdrs) sum += kv.first.size() + kv.second.size() + 32;
      if (sum > ml) {
        std::cout << "ERR " << bi << " 6\n";
        err = true;
        break;
      }
      std::cout << "B " << bi << " " << hdrs.size();
      for (auto& kv : hdrs)
        std::cout << " " << hex_encode(kv.first) << "," << hex_encode(kv.second);
      std::cout << "\nZ " << dec.dyntab.current_size() << "\n";
    }
    if (!err) std::cout << "OK\n";
  }
  return 0;
}

static int run_frame() {
  std::string line;
  while (std::getline(std::cin, line)) {
    while (!line.empty() && line.back() == '\r') line.pop_back();
    if (line.empty()) continue;
    std::istringstream is(line);
    size_t max = 0;
    std::string hs;
    is >> max >> hs;
    auto data = hex_decode(hs);
    if (data.size() < 9) { std::cout << "INC 9\n"; continue; }
    hidi::frame_header h = hidi::frame_header::parse(std::span<const hpack::byte_t>(data.data(), 9));
    if (h.length > max) { std::cout << "CERR 6\n"; continue; }
    if (data.size() < 9 + h.length) {
      std::cout << "INC " << (9 + h.length) << "\n"; continue;
    }
    std::span<const hpack::byte_t> payload(data.data() + 9, h.length);
    try {
      if (h.type == hidi::frame_e::RST_STREAM) {
        (void)hidi::rst_stream::parse(h, payload);
      } else if (h.type == hidi::frame_e::PING) {
        (void)hidi::ping_frame::parse(h, payload);
      } else if (h.type == hidi::frame_e::GOAWAY) {
        (void)hidi::goaway_frame::parse(h, payload);
      } else if (h.type == hidi::frame_e::WINDOW_UPDATE) {
        (void)hidi::window_update_frame::parse(h, payload);
      } else if (h.type == hidi::frame_e::SETTINGS) {
        hidi::settings_frame::parse(h, payload, [](hidi::setting_t) {});
      }
    } catch (const hidi::stream_error& e) {
      std::cout << "SERR " << e.streamid << " " << (uint32_t)e.errc << "\n"; continue;
    } catch (const hidi::protocol_error& e) {
      std::cout << "CERR " << (uint32_t)e.errc << "\n"; continue;
    }
    std::cout << "HDR " << (unsigned)data[3] << " " << (unsigned)data[4] << " "
              << h.streamid << " " << h.length << "\n";
  }
  return 0;
}

int main(int argc, char** argv) {
  if (argc > 1 && std::strcmp(argv[1], "frame") == 0) return run_frame();
  return run_hpack();
}
