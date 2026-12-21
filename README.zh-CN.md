<div align="center">

# anhttp2

**纯 AnLang 的 sans-IO HTTP/2（RFC 9113）与 HPACK（RFC 7541）库**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![language](https://img.shields.io/badge/language-AnLang-2b6cb0)](https://github.com/Antruly/AnLangCode)
[![HTTP/2](https://img.shields.io/badge/HTTP%2F2-RFC%209113-0f766e)](docs/COMPLIANCE.md)
[![HPACK](https://img.shields.io/badge/HPACK-RFC%207541-0f766e)](docs/COMPLIANCE.md)

[合规说明](docs/COMPLIANCE.md) · [基准测试](docs/BENCHMARKS.md) ·
[贡献指南](CONTRIBUTING.md) · [English](README.md)

</div>

## 概览

anhttp2 用纯 AnLang 实现 HTTP/2 帧层、HPACK 头压缩、HTTP 语义校验和接收侧
连接/流状态机（含流量控制），不做 socket/IO/事件循环。行为以 nghttp2 1.72.0
严格语义为准，并与 nghttp2、verilith-h2、hidi/hpack 做差分对拍。

- **帧层**：全部 10 种标准帧（DATA、HEADERS、PRIORITY、RST_STREAM、SETTINGS、
  PUSH_PROMISE、PING、GOAWAY、WINDOW_UPDATE、CONTINUATION）及未知帧的解析与
  序列化，连接级/流级错误区分。
- **HPACK**：整数、原样/Huffman 字符串（EOS 与 padding 校验）、静态表、动态表
  淘汰与大小更新、header list size、增量索引/不索引/永不索引、严格
  COMPRESSION_ERROR。
- **HTTP 语义**：伪头顺序与重复、必须小写、禁用连接特定头、`te: trailers`、
  content-length 一致性、请求/响应/trailer 校验。
- **连接状态机**：服务端前言、SETTINGS 应用、CONTINUATION 连续性、流 id/状态
  规则、连接与流窗口、MAX_CONCURRENT_STREAMS、MAX_HEADER_LIST_SIZE、
  PING/GOAWAY/RST_STREAM/PRIORITY、增量且 split 无关的 `conn_feed`、事件队列
  与 header 访问器。

## 快速开始

```sh
make check
make build
make test          # logic_test、RFC 向量、差分、split、fuzz
make lib           # C ABI 共享库 build/libanhttp2.so
make capi-test     # C ABI ctypes 冒烟 + C11 冒烟
make bench         # 五套实现交替基准（需要开发期参考物）
make bench-capi    # 同一消息集上的 C ABI 微基准
```

工具链默认指向本机 AnLangCode checkout（`/home/zwy/projects/AnLangCode/build/anlangc`
与 `/home/zwy/projects/AnLangCode/anlang/lib/std`），其提供优化路径所用的字节缓冲与
unchecked SIMD 原语；可通过 `ANLANGC=... ANLANG_STD=...` 或 Makefile 中的参考物变量
覆盖为其它快照。

CLI 冒烟（`build/anhttp2` 从 stdin 每行读一条用例）：

```sh
printf '16384 1 000000000400000000\n' | ./build/anhttp2 frame
printf '4096 65536 1 828684418cf1e3c2e5f23a6ba0ab90f4ff\n' | ./build/anhttp2 hpack-decode
printf 'req 4 3a6d6574686f64 474554 ...\n' | ./build/anhttp2 http
```

模式：`frame`、`huff-encode`、`huff-decode`、`hpack-decode`、`hpack-encode`、
`http`、`conn`。

## API

header spans 使用调用方复用的 `std.vec` u32 句柄，每头 4 个 u32
（`[name_off, name_len, value_off, value_len]`，相对 body 池字符串偏移）；
`hdr_count` / `hdr_name` / `hdr_value` 位于 `src/model.anl`。

### 帧层（`src/frame.anl`）

`frame_parse` / `frame_parse_role` 返回 `frame_view`（状态、need、错误码/
流、帧头字段、data/payload span、padding、优先级、promised、opaque、
setting 计数）；`frame_ser_*` 覆盖全部帧型，带范围与 max_frame_size 校验。

### HPACK（`src/hpack.anl`、`src/huffman.anl`）

`hpack_dec_new` / `hpack_dec_set_max_table_size` /
`hpack_dec_set_max_header_list_size` / `hpack_dec_decode` / `hpack_dec_free`；
`hpack_enc_new` / `hpack_enc_set_table_size` / `hpack_enc_set_huffman` /
`hpack_enc_encode` / `hpack_enc_free`；`huffman_encode` / `huffman_decode`，
以及写入调用方复用 `bytes` 缓冲、不分配结果字符串的
`huffman_decode_into(out, s, off, len)`。

### HTTP 语义（`src/http.anl`）

`http_validate_request`、`http_validate_response`、`http_validate_trailer`、
`http_content_length`。

### 连接状态机（`src/conn.anl`）

```lisp
(let h (call conn_new_ex role max_frame_size max_header_list_size max_conc initial_window))
(let r (call conn_feed h buf off len))
(let n (call conn_ev_count h))
(call conn_ev_type h i) (call conn_ev_stream h i) (call conn_ev_flags h i)
(call conn_ev_data h i buf) (call conn_ev_hdr_count h i)
(call conn_ev_hdr_name h i j) (call conn_ev_hdr_value h i j)
(call conn_begin_stream h) (call conn_window_update_local h stream inc)
(call conn_free h)
```

每次 `conn_feed` 开始时清空事件队列，需在下一次 feed 前消费。DATA/未知帧
payload 零拷贝引用本次 feed 的 buffer；跨 feed 拼帧的内部缓冲以 pin 字符串
返回，偏移始终有效。HEADERS/PUSH_PROMISE 与 CONTINUATION 合并为一个解码后的
header list 事件；HPACK 错误为连接级 COMPRESSION_ERROR，语义错误为流级
PROTOCOL_ERROR。

### C ABI（`include/anhttp2.h`、`src/capi.anl`）

`make lib` 构建 `build/libanhttp2.so`，导出 88 个 `anhttp2_*` C 符号，供
C/C++ 消费者（例如 libuvcpp 的 HTTP/2 层）使用：HPACK 编解码器句柄与结果访问器、
动态表/头列表大小限制与大小更新、通过 `hpack_enc_encode_flags` 支持的
never-indexed/敏感头与 without-index 标志；全部标准帧及未知帧的解析字段/
settings/payload 访问器与帧构建器；接收侧连接状态机（`conn_new`/`conn_feed`
产生 DATA、HEADERS、SETTINGS、PING、GOAWAY、PRIORITY、RST_STREAM、
WINDOW_UPDATE、未知帧和流错误事件，以及流状态/窗口/本地流 id 辅助函数）。
输出采用与 anhttp1/anjson 一致的调用方缓冲区语义（size query、
`BUFFER_TOO_SMALL` 返回所需长度、可选结尾 NUL），`anhttp2_error_name` /
`anhttp2_hpack_error_name` 提供错误名。句柄为单线程对象；AnLang 运行时全局
分配无锁，多线程需外部加锁或每线程隔离运行时。`ldd` 只依赖 libc。接收侧
API 尚无发送队列/发送侧流状态；所有权、错误码、完整符号表及 libuvcpp 集成
缺口见 [docs/C_API.md](docs/C_API.md)。

## 合规与测试

- `tests/logic_test.anl`：RFC 7541 Appendix C 编解码逐字节断言、Huffman 边界、
  帧往返与错误、HTTP 语义、连接事件/错误/split。
- `tests/rfc_test.py`：C.1-C.4 解码向量、C.1/C.2 精确编码，动态表大小更新与
  CONTINUATION（简报中的 C.5/C.6）。
- `tests/diff_test.py`：帧层对 verilith-h2 2464 条（2448 一致，16 条白名单差异：
  padding 错误分类与 PRIORITY 自依赖）；帧头/校验对 hidi 467+406 条 0 差异；
  HPACK 对 nghttp2 1717/1717、对 hidi 1714/1717（hidi 对 3 条畸形 Huffman 较
  宽松）；编码往返 600/600。
- `tests/split_test.py`：9 组连接语料每个单字节切分点及逐字节喂入，共 744 次
  split 全部一致。
- `tests/fuzz_test.py`：301 条随机连接流 split 一致、1500 条随机 HPACK 块、
  600 条 Huffman 往返、800 条随机 Huffman 输入。
- `tests/capi_smoke.py`（ctypes，14,611 项检查）与 `tests/capi_c_smoke.c`
  （89 项检查）：HPACK 向量/错误/表更新/标志、帧解析构建往返与错误路径、
  连接事件/split/前言/流/窗口行为、无效句柄与缓冲区语义；HPACK 和帧结果与
  现有 `build/anhttp2` CLI 路径交叉核对。
- 白名单、RFC 引用与已知限制见 [docs/COMPLIANCE.md](docs/COMPLIANCE.md)；
  C ABI 细节见 [docs/C_API.md](docs/C_API.md)。

## 基准测试

`tests/bench/` 五列同口径：nghttp2 `-O3`、nghttp2 `-O3 -march=native`、hidi
(hpacklib + h2protocol)、anhttp2 `--cpu native`、anhttp2 `--cpu baseline`。
负载：`hpack_decode_browser`、`hpack_decode_100`、`hpack_encode_browser`、
`hpack_encode_100`、`huffman_decode`、`frame_parse_small`、`data_16k`、
`request_stream`、`headers_block`。

第五轮结果（3×15 轮交替、`taskset -c 0`，中位/min）见
[docs/BENCHMARKS.md](docs/BENCHMARKS.md)。anhttp2 native 对 nghttp2 全部 9 条
达 **1.74x-6.81x**，对 hidi 全部 9 条达 **1.42x-4.39x**。`data_16k` 为
**172.8 ns**（对 nghttp2 3.87x、对 hidi **1.62x**）：基准把帧保存在可复用
`bytes` 缓冲中，用 `bytes.data_addr` 取得基址并对校验和做 32 字节对齐的
SIMD 扫描（首尾 32 字节按 mod 8 字节通道折叠，主体保持 512 字节八累加器
展开，折叠结果按对齐偏移旋转）。`huffman_decode` 为 **1.80x nghttp2 /
1.42x hidi**；`request_stream` 为 **6.81x / 2.80x**（callgrind Ir 从 17.21M
降到 **11.39M**），`headers_block` 2.11x / 2.08x。新增
`huffman_decode_into` 调用方缓冲路径在同一 bundle 上测得 **10.68 us/op**、
峰值 RSS **2.6 MB**（`tests/bench/run_into.py`），低于 hidi 的 3.7 MB；
保留旧字符串返回 API 时整包峰值 **10.4 MB**，其中约 8 MB 是 2000 次
`huffman_decode` 保留的不可变输出字符串。第一阶段目标（对 nghttp2 全部
≥1.2x 且对 hidi 在 ±5% 内或更快）以及第二阶段性能目标（对 hidi 全部
≥1.2x）均已达到；第二阶段“整包 RSS 低于两者”在使用调用方缓冲 API 时低于
hidi，但仍比 nghttp2 峰值高约 0.8 MB（仅 huffman into 单进程为 1.8-1.9 MB，
与 nghttp2 峰值相当）；旧字符串 API 仍受运行时无可释放字符串限制。剩余瓶颈
与所需原语（字符串释放/arena 重置、免清零长度推进）记录在
`docs/BENCHMARKS.md`。另有独立的 C ABI 微基准（`make bench-capi`，C ABI 路径
ns/op 与 Callgrind Ir/op，同消息集，非 HttpArena 结果），结果同样记录在
`docs/BENCHMARKS.md`。未通过更换负载或口径隐藏差距。

## 状态

pre-1.0。简报要求的功能范围已实现并通过测试；性能优化仍在向第二阶段推进。变更列表见
[CHANGELOG.md](CHANGELOG.md)，合规说明见
[docs/COMPLIANCE.md](docs/COMPLIANCE.md)。

## 许可证

MIT — 见 [LICENSE](LICENSE)。开发期参考（nghttp2、hidi、hpack、verilith-h2）
仅用于对照与基准，不随仓库分发；见
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
