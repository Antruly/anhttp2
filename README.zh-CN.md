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
- **连接状态机**：服务端前言、SETTINGS 应用（含 ENABLE_CONNECT_PROTOCOL/
  NO_RFC7540_PRIORITIES 与 sans-IO SETTINGS ACK 超时）、CONTINUATION 连续性、
  流 id/状态规则、连接与流窗口（含 padding 精确扣减）、
  MAX_CONCURRENT_STREAMS、MAX_HEADER_LIST_SIZE、PING/GOAWAY/RST_STREAM/
  PRIORITY、增量且 split 无关的 `conn_feed`、事件队列与 header 访问器。
- **完整双向驱动**：请求/响应/headers/DATA 提交、DATA/HEADERS 可选 padding、
  server push（PUSH_PROMISE 与 promised 流）、两阶段 graceful shutdown/drain、
  1xx 序列、重复头/cookie 保留、extended CONNECT `:protocol` 门控、ALTSVC/
  ORIGIN/PRIORITY_UPDATE 扩展帧、RFC 9218 Priority 解析、stream user_data 与
  可选 close 事件、零拷贝借用视图和批量事件读取。

## 快速开始

```sh
make check
make build
make test          # logic_test、RFC 向量、差分、split、fuzz
make lib           # C ABI 共享库 build/libanhttp2.so
make capi-test     # C ABI ctypes/C11 冒烟 + 双向连接驱动冒烟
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

`make lib` 构建 `build/libanhttp2.so`，导出 146 个 `anhttp2_*` C 符号，供
C/C++ 消费者（例如 libuvcpp 的 HTTP/2 层）使用：HPACK 编解码器句柄与结果访问器、
动态表/头列表大小限制与大小更新、通过 `hpack_enc_encode_flags` 支持的
never-indexed/敏感头与 without-index 标志；全部标准帧及未知帧的解析字段/
settings/payload 访问器与帧构建器；完整的双向连接驱动（`conn_new`/`conn_feed`
接收事件，加上 `conn_start`/`submit_request`/`submit_response`/`submit_headers`/
`submit_data` 的 HPACK HEADERS/CONTINUATION 与受流控 DATA 提交、SETTINGS/PING/
WINDOW_UPDATE/RST_STREAM/GOAWAY/PRIORITY 提交、自动 ACK 与窗口更新策略、
共享编解码器动态表协商、`conn_poll` 部分输出队列，以及设置/状态/错误访问器）。
输出采用与 anhttp1/anjson 一致的调用方缓冲区语义（size query、
`BUFFER_TOO_SMALL` 返回所需长度、可选结尾 NUL），`anhttp2_error_name` /
`anhttp2_hpack_error_name` 提供错误名。句柄为单线程对象；AnLang 运行时全局
分配无锁，多线程需外部加锁或每线程隔离运行时。`ldd` 只依赖 libc。所有权、
驱动策略、错误码、完整符号表及剩余 libuvcpp 集成缺口见
[docs/C_API.md](docs/C_API.md)。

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
- `tests/capi_driver_smoke.py`（ctypes，9,114 项检查）与
  `tests/capi_c_driver_smoke.c`（C11，63 项检查）：内存内客户端↔服务端双向
  驱动会话，覆盖 SETTINGS 协商与 ACK 计数、请求/响应/多流并发/trailers、
  HEADERS+CONTINUATION 分片与任意切分输入、敏感头标志、流控阻塞/续发
  （自动与显式 WINDOW_UPDATE）、SETTINGS 初始窗口调整、PING 自动/显式 ACK、
  RST_STREAM/GOAWAY（含连接错误自动 GOAWAY）、部分 poll 重试、HPACK 动态表
  大小同步以及错误/无效句柄路径；输出帧/块还用独立帧/HPACK 访问器核对。
  使用 `make capi-driver-test`（也包含在 `make capi-test` 中）运行。
- `tests/capi_feature_smoke.py`（ctypes，688 项检查）与
  `tests/capi_c_feature_smoke.c`（C11，18 项检查）：extended CONNECT、server
  push、padded DATA/HEADERS 与流控精确扣减、1xx/cookie/重复头、graceful
  shutdown/drain、SETTINGS 超时、ALTSVC/ORIGIN/PRIORITY_UPDATE、RFC 9218 解析
  与 urgency/incremental/公平调度、可选 AUTO_RST_STREAM 与 cookie 拆分、
  stream user_data/close 事件、借用视图与批量事件读取。
- `tests/capi_leak_test.c`（`make capi-leak-test`）：0/1 KiB/16 KiB body 与
  10 万次 1 字节请求循环预热后 RSS 增长 0 KB；`conn_free` 后 RSS 回落。
- `tests/h2spec_test.sh` + `tests/h2spec_server.py`：可选对库驱动 C ABI
  server 运行 h2spec 2.6.0 h2c（实测 146/146）。
- 白名单、RFC 引用与已知限制见 [docs/COMPLIANCE.md](docs/COMPLIANCE.md)；
  C ABI 细节见 [docs/C_API.md](docs/C_API.md)。

## 基准测试

`tests/bench/` 五列同口径：nghttp2 `-O3`、nghttp2 `-O3 -march=native`、hidi
(hpacklib + h2protocol)、anhttp2 `--cpu native`、anhttp2 `--cpu baseline`。
负载：`hpack_decode_browser`、`hpack_decode_100`、`hpack_encode_browser`、
`hpack_encode_100`、`huffman_decode`、`frame_parse_small`、`data_16k`、
`request_stream`、`headers_block`。

第九轮（缓存/driver 收尾，`3 x 15` 交替轮次、`taskset -c 0`、主机负载约 6-7；
原始 JSON/CSV 位于 `results/`）结果见 [docs/BENCHMARKS.md](docs/BENCHMARKS.md)：
对 nghttp2 **9/9 均 ≥2.24x**（2.24x-11.56x）；对 hidi 7/9 ≥2x
（`hpack_decode_browser` 2.11x、`hpack_decode_100` 2.65x、
`hpack_encode_browser` 6.92x、`hpack_encode_100` 2.59x、
`frame_parse_small` 5.38x、`request_stream` 4.31x、`headers_block` 2.22x），
`huffman_decode` 1.72x（caller-buffer `huffman_decode_into` 为 6014.6 ns /
2.35x hidi，RSS 2336 KB）与 `data_16k` 1.68x（校验和/u8x32 硬件上限）未达；
未改动负载、迭代、消息集或校验和语义。45 轮完整流程基准中 request/response
3.27x、1 KiB 2.88x、小窗口 2.28x、push 2.57x；32 KiB 大流 0.49x（C ABI
语义要求三次 32 KiB 拷贝 vs nghttp2 一次 provider 拷贝；实测 32 KiB memcpy
下限约 966 ns），RST close 1.15x（未达项如实列出）。峰值 RSS 10,384 KB
（anhttp2 native；nghttp2 1,988-2,052 KB，hidi 3,940 KB）。
`make capi-leak-test` 各场景预热后 RSS 增长 0 KB（含 100k 次 1 字节请求）。
C ABI `frame_parse_small` 为 42.5 ns / 9.25x direct（Ir/op 682）；
`hpack_encode_browser` C ABI 145.6 ns。h2spec 2.6.0 h2c 146/146。
数字均为实测，不写“全面超越”。

## 状态

pre-1.0。接收与双向驱动、HTTP 语义、server push、padding、graceful
shutdown、扩展帧、RFC 9218 解析与受流控阻塞出站 DATA 的简化
urgency/incremental 调度、可选自动 RST_STREAM 与 cookie 拆分、C ABI 借用
视图/批量事件与 h2spec 146/146 均已实现并测试。剩余限制：无 RFC 7540
依赖树/权重调度器，不自动解析/应用 `priority` 头或 PRIORITY_UPDATE 负载
（需显式调用优先级 API），无 C 回调函数指针层（采用显式事件契约），发送侧
HTTP 语义校验保持基础范围。详见 [CHANGELOG.md](CHANGELOG.md) 与
[docs/COMPLIANCE.md](docs/COMPLIANCE.md)。

## 许可证

MIT — 见 [LICENSE](LICENSE)。开发期参考（nghttp2、hidi、hpack、verilith-h2）
仅用于对照与基准，不随仓库分发；见
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
