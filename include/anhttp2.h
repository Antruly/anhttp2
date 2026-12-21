#ifndef ANHTTP2_H
#define ANHTTP2_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * anhttp2 C ABI
 *
 * Shared library: build/libanhttp2.so (Linux ELF x86-64, System V ABI).
 * Link with -lanhttp2 or load with dlopen(); exported symbols use the
 * anhttp2_ prefix.
 *
 * Ownership and lifetimes:
 *   - Decoder/encoder/connection handles are opaque int64_t values (> 0).
 *     Free them with the matching *_free function; <= 0 is a no-op. Using a
 *     handle after free or freeing it twice is undefined behavior.
 *   - HPACK decode results, frame parse results and connection events copy
 *     all returned payload bytes into private storage or caller buffers.
 *     Caller input pointers are never retained after the call returns.
 *   - Every handle is single-threaded. The AnLang runtime keeps process-global
 *     allocation state without a lock; synchronize calls externally, or
 *     isolate runtimes per thread (for example with dlmopen(LM_ID_NEWLM, ...)
 *     or separate .so copies).
 *
 * Buffer semantics (copy accessors and encode/build outputs):
 *   - out_len must be non-NULL and receives the byte length, excluding the
 *     optional trailing NUL.
 *   - out == NULL with cap == 0 is a size query. A non-empty value returns
 *     ANHTTP2_ERR_BUFFER_TOO_SMALL with *out_len set to the required length;
 *     a zero-length value returns ANHTTP2_OK with *out_len = 0.
 *   - out == NULL with cap > 0 is ANHTTP2_ERR_INVALID_ARGUMENT.
 *   - cap < len returns ANHTTP2_ERR_BUFFER_TOO_SMALL with *out_len = len and
 *     leaves out untouched.
 *   - cap >= len writes len bytes. If cap >= len + 1, a trailing NUL is also
 *     written at out[len] (NUL is not included in *out_len).
 *   - Strings/bytes may contain embedded NUL; always trust *out_len.
 */

typedef int64_t anhttp2_hpack_decoder;
typedef int64_t anhttp2_hpack_encoder;
typedef int64_t anhttp2_hpack_result;
typedef int64_t anhttp2_frame_result;

/* Local return codes. */
typedef enum anhttp2_rc {
    ANHTTP2_OK = 0,
    ANHTTP2_ERR_INVALID_ARGUMENT = -1,
    ANHTTP2_ERR_NO_MEMORY = -2,
    ANHTTP2_ERR_BUFFER_TOO_SMALL = -3,
    ANHTTP2_ERR_NO_HEADER = -4
    /*
     * Frame/HPACK builders may also return HTTP/2 error codes mapped as
     * -100 - code (for example PROTOCOL_ERROR=1 -> -101, FRAME_SIZE_ERROR=6
     * -> -106), or HPACK encoder errors mapped as -200 - hpack_err.
     */
} anhttp2_rc;

/* HPACK result status and error codes (RFC 7541). */
typedef enum anhttp2_hpack_status {
    ANHTTP2_HPACK_STATUS_OK = 0,
    ANHTTP2_HPACK_STATUS_ERROR = 1
} anhttp2_hpack_status;

typedef enum anhttp2_hpack_err {
    ANHTTP2_HPACK_ERR_NONE = 0,
    ANHTTP2_HPACK_ERR_INTEGER = 1,
    ANHTTP2_HPACK_ERR_INDEX = 2,
    ANHTTP2_HPACK_ERR_STRING = 3,
    ANHTTP2_HPACK_ERR_HUFFMAN = 4,
    ANHTTP2_HPACK_ERR_TABLE_UPDATE = 5,
    ANHTTP2_HPACK_ERR_LIST_SIZE = 6,
    ANHTTP2_HPACK_ERR_SEMANTICS = 7
} anhttp2_hpack_err;

/* Frame parse status, role and HTTP/2 frame types (RFC 9113). */
typedef enum anhttp2_fv_status {
    ANHTTP2_FV_INCOMPLETE = 0,
    ANHTTP2_FV_FRAME = 1,
    ANHTTP2_FV_CONN_ERROR = 2,
    ANHTTP2_FV_STREAM_ERROR = 3
} anhttp2_fv_status;

typedef enum anhttp2_role {
    ANHTTP2_ROLE_CLIENT = 0,
    ANHTTP2_ROLE_SERVER = 1
} anhttp2_role;

/*
 * Frame parsing.
 *
 * anhttp2_frame_parse(data, len, max_frame_size, role) copies the input and
 * parses at most one frame from data[0..len). It returns a result handle > 0
 * or 0 for invalid arguments/allocation failure. Incomplete input, frame
 * errors and stream errors are normal results:
 *   status 0 (INCOMPLETE)     need = total bytes required from the start
 *   status 1 (FRAME)          complete frame; consumed = 9 + length
 *   status 2 (CONN_ERROR)     error_code is an HTTP/2 connection error
 *   status 3 (STREAM_ERROR)   error_stream/error_code describe the stream error
 * payload/data spans and settings entries are copied by their accessors and
 * remain valid until anhttp2_frame_result_free().
 */
anhttp2_frame_result anhttp2_frame_parse(const uint8_t *data, size_t len,
                                         uint64_t max_frame_size,
                                         uint64_t role);
void anhttp2_frame_result_free(anhttp2_frame_result result);
int64_t anhttp2_frame_status(anhttp2_frame_result result);
uint64_t anhttp2_frame_need(anhttp2_frame_result result);
uint64_t anhttp2_frame_error_code(anhttp2_frame_result result);
uint64_t anhttp2_frame_error_stream(anhttp2_frame_result result);
uint64_t anhttp2_frame_type(anhttp2_frame_result result);
uint64_t anhttp2_frame_flags(anhttp2_frame_result result);
uint64_t anhttp2_frame_stream_id(anhttp2_frame_result result);
uint64_t anhttp2_frame_length(anhttp2_frame_result result);
uint64_t anhttp2_frame_consumed(anhttp2_frame_result result);
uint64_t anhttp2_frame_payload_off(anhttp2_frame_result result);
uint64_t anhttp2_frame_payload_len(anhttp2_frame_result result);
uint64_t anhttp2_frame_data_off(anhttp2_frame_result result);
uint64_t anhttp2_frame_data_len(anhttp2_frame_result result);
uint64_t anhttp2_frame_pad_len(anhttp2_frame_result result);
uint64_t anhttp2_frame_has_priority(anhttp2_frame_result result);
uint64_t anhttp2_frame_exclusive(anhttp2_frame_result result);
uint64_t anhttp2_frame_dependency(anhttp2_frame_result result);
uint64_t anhttp2_frame_weight(anhttp2_frame_result result);
uint64_t anhttp2_frame_rst_code(anhttp2_frame_result result);
uint64_t anhttp2_frame_last_stream(anhttp2_frame_result result);
uint64_t anhttp2_frame_promised_stream(anhttp2_frame_result result);
uint64_t anhttp2_frame_ping_opaque(anhttp2_frame_result result);
uint64_t anhttp2_frame_setting_count(anhttp2_frame_result result);
uint64_t anhttp2_frame_setting_id(anhttp2_frame_result result, size_t idx);
uint64_t anhttp2_frame_setting_value(anhttp2_frame_result result, size_t idx);
int64_t anhttp2_frame_payload(anhttp2_frame_result result, uint8_t *out,
                              size_t cap, size_t *out_len);
int64_t anhttp2_frame_data(anhttp2_frame_result result, uint8_t *out,
                           size_t cap, size_t *out_len);
int64_t anhttp2_frame_payload_view(anhttp2_frame_result result,
                                   const uint8_t **ptr, size_t *len);
int64_t anhttp2_frame_data_view(anhttp2_frame_result result,
                                const uint8_t **ptr, size_t *len);

/*
 * Frame builders. All copy into a caller buffer using the buffer semantics
 * above. On serializer failure they return -100 - http2_error_code (for
 * example -101 PROTOCOL_ERROR, -106 FRAME_SIZE_ERROR).
 */
int64_t anhttp2_frame_header_build(uint64_t length, uint64_t type,
                                   uint64_t flags, uint64_t stream_id,
                                   uint8_t *out, size_t cap, size_t *out_len);
int64_t anhttp2_frame_build(uint64_t type, uint64_t flags,
                            uint64_t stream_id, const uint8_t *payload,
                            size_t payload_len, uint8_t *out, size_t cap,
                            size_t *out_len);
int64_t anhttp2_frame_build_data(uint64_t stream_id, bool end_stream,
                                 bool padded, uint64_t pad_len,
                                 const uint8_t *data, size_t data_len,
                                 uint64_t max_frame_size, uint8_t *out,
                                 size_t cap, size_t *out_len);
int64_t anhttp2_frame_build_headers(uint64_t stream_id, bool end_stream,
                                    bool end_headers, bool padded,
                                    uint64_t pad_len, bool has_priority,
                                    bool exclusive, uint64_t dependency,
                                    uint64_t weight, const uint8_t *fragment,
                                    size_t fragment_len,
                                    uint64_t max_frame_size, uint8_t *out,
                                    size_t cap, size_t *out_len);
int64_t anhttp2_frame_build_priority(uint64_t stream_id, bool exclusive,
                                     uint64_t dependency, uint64_t weight,
                                     uint8_t *out, size_t cap,
                                     size_t *out_len);
int64_t anhttp2_frame_build_rst_stream(uint64_t stream_id,
                                       uint64_t error_code, uint8_t *out,
                                       size_t cap, size_t *out_len);
int64_t anhttp2_frame_build_settings(bool ack, const uint8_t *params,
                                     size_t params_len, uint64_t max_frame_size,
                                     uint64_t role, uint8_t *out, size_t cap,
                                     size_t *out_len);
int64_t anhttp2_frame_build_push_promise(uint64_t stream_id, bool end_headers,
                                         bool padded, uint64_t pad_len,
                                         uint64_t promised,
                                         const uint8_t *fragment,
                                         size_t fragment_len,
                                         uint64_t max_frame_size,
                                         uint8_t *out, size_t cap,
                                         size_t *out_len);
int64_t anhttp2_frame_build_ping(bool ack, uint64_t opaque, uint8_t *out,
                                 size_t cap, size_t *out_len);
int64_t anhttp2_frame_build_goaway(uint64_t last_stream_id,
                                   uint64_t error_code, const uint8_t *debug,
                                   size_t debug_len, uint64_t max_frame_size,
                                   uint8_t *out, size_t cap, size_t *out_len);
int64_t anhttp2_frame_build_window_update(uint64_t stream_id,
                                          uint64_t increment, uint8_t *out,
                                          size_t cap, size_t *out_len);
int64_t anhttp2_frame_build_continuation(uint64_t stream_id,
                                         bool end_headers,
                                         const uint8_t *fragment,
                                         size_t fragment_len,
                                         uint64_t max_frame_size,
                                         uint8_t *out, size_t cap,
                                         size_t *out_len);
int64_t anhttp2_frame_build_unknown(uint64_t type, uint64_t flags,
                                    uint64_t stream_id,
                                    const uint8_t *payload,
                                    size_t payload_len,
                                    uint64_t max_frame_size, uint8_t *out,
                                    size_t cap, size_t *out_len);

/*
 * HPACK decoder/encoder.
 *
 * anhttp2_hpack_decoder_new(max_table_size) creates a decoder with
 * max_table_size as the maximum dynamic table size accepted in blocks (the
 * peer's SETTINGS_HEADER_TABLE_SIZE limit). The encoder's max_table_size is
 * its initial dynamic table capacity; changing it later is described below.
 *
 * anhttp2_hpack_decode_block(dec, data, len) copies the block, decodes it
 * with the decoder's current dynamic table, and returns a result handle > 0,
 * or 0 for invalid arguments/allocation failure. A malformed block is a
 * normal result: status == ANHTTP2_HPACK_STATUS_ERROR and error is one of
 * ANHTTP2_HPACK_ERR_*. Header names/values are copied into the result and
 * remain valid until anhttp2_hpack_result_free().
 *
 * Header input records for anhttp2_hpack_encode_headers() use this layout
 * (x86-64 System V, sizeof == 40; verified by the C smoke test):
 *   flags bit 0 = never-indexed (sensitive), bit 1 = without-indexing.
 *   flags == 0 uses the encoder's default policy (incremental indexing when
 *   the entry fits, otherwise without-indexing). When both bits are set,
 *   never-indexed takes precedence.
 */
typedef struct anhttp2_header {
    const uint8_t *name;
    size_t name_len;
    const uint8_t *value;
    size_t value_len;
    uint32_t flags;
    uint32_t reserved;
} anhttp2_header;

enum {
    ANHTTP2_HEADER_NEVER_INDEX = 1u << 0,
    ANHTTP2_HEADER_NO_INDEX = 1u << 1
};

anhttp2_hpack_decoder anhttp2_hpack_decoder_new(uint64_t max_table_size);
void anhttp2_hpack_decoder_free(anhttp2_hpack_decoder dec);
int64_t anhttp2_hpack_decoder_set_max_table_size(anhttp2_hpack_decoder dec,
                                                 uint64_t max_size);
int64_t anhttp2_hpack_decoder_set_max_header_list_size(anhttp2_hpack_decoder dec,
                                                       uint64_t max_size);
uint64_t anhttp2_hpack_decoder_table_bytes(anhttp2_hpack_decoder dec);

anhttp2_hpack_result anhttp2_hpack_decode_block(anhttp2_hpack_decoder dec,
                                                const uint8_t *data, size_t len);
void anhttp2_hpack_result_free(anhttp2_hpack_result result);
int64_t anhttp2_hpack_result_status(anhttp2_hpack_result result);
int64_t anhttp2_hpack_result_error(anhttp2_hpack_result result);
uint64_t anhttp2_hpack_result_header_count(anhttp2_hpack_result result);
uint64_t anhttp2_hpack_result_table_bytes(anhttp2_hpack_result result);
int64_t anhttp2_hpack_result_header_name(anhttp2_hpack_result result, size_t idx,
                                         uint8_t *out, size_t cap,
                                         size_t *out_len);
int64_t anhttp2_hpack_result_header_value(anhttp2_hpack_result result, size_t idx,
                                          uint8_t *out, size_t cap,
                                          size_t *out_len);
int64_t anhttp2_hpack_result_header_name_view(anhttp2_hpack_result result,
                                              size_t idx, const uint8_t **ptr,
                                              size_t *len);
int64_t anhttp2_hpack_result_header_value_view(anhttp2_hpack_result result,
                                               size_t idx, const uint8_t **ptr,
                                               size_t *len);

anhttp2_hpack_encoder anhttp2_hpack_encoder_new(uint64_t max_table_size);
void anhttp2_hpack_encoder_free(anhttp2_hpack_encoder enc);
int64_t anhttp2_hpack_encoder_set_table_size(anhttp2_hpack_encoder enc,
                                             uint64_t max_size);
int64_t anhttp2_hpack_encoder_set_table_size_now(anhttp2_hpack_encoder enc,
                                                 uint64_t max_size);
int64_t anhttp2_hpack_encoder_set_huffman(anhttp2_hpack_encoder enc,
                                          bool enabled);
int64_t anhttp2_hpack_encode_headers(anhttp2_hpack_encoder enc,
                                     const anhttp2_header *headers,
                                     size_t count, uint8_t *out, size_t cap,
                                     size_t *out_len);

/* Copy a human-readable HPACK error name (0..7). */
int64_t anhttp2_hpack_error_name(int64_t code, uint8_t *out, size_t cap,
                                 size_t *out_len);

/* Copy a human-readable name for local negative codes or HTTP/2 error codes 0..13. */
int64_t anhttp2_error_name(int64_t code, uint8_t *out, size_t cap,
                           size_t *out_len);

/*
 * Connection (receive-side state machine) C ABI.
 *
 * anhttp2_conn_new(role, max_frame_size, max_header_list_size,
 *                  max_concurrent_streams, initial_window_size)
 * creates a connection handle (> 0) or returns 0 for invalid arguments or
 * allocation failure. role is ANHTTP2_ROLE_CLIENT or ANHTTP2_ROLE_SERVER.
 *
 * anhttp2_conn_feed(conn, data, len, &consumed, &error_code, &stream_id)
 * copies data into a private buffer, feeds it incrementally, and returns
 * ANHTTP2_FEED_OK / ANHTTP2_FEED_MORE / ANHTTP2_FEED_CONN_ERROR (or a
 * negative local error code for invalid arguments/no memory). Events are
 * cleared at the start of each feed; consume them before the next feed.
 * Input spans in events are copied by the accessors, so the caller buffer is
 * never retained. A connection error is sticky: later feeds return
 * ANHTTP2_FEED_CONN_ERROR with the stored error code.
 *
 * Events (ANHTTP2_EV_*):
 *   DATA           event_data = payload; flags incl. END_STREAM
 *   HEADERS        header accessors; flags incl. END_STREAM/END_HEADERS
 *   PUSH_PROMISE   header accessors; aux1 = promised stream id
 *   PRIORITY       aux1 = exclusive, aux2 = dependency, aux3 = weight
 *   RST_STREAM     aux1 = error code
 *   SETTINGS       aux1 = count; setting_id/value accessors; flags ACK
 *   PING           event_ping_opaque; flags ACK
 *   GOAWAY         aux1 = last stream id, aux2 = error code; event_data = debug
 *   WINDOW_UPDATE  stream (0 = connection); aux1 = increment
 *   UNKNOWN        aux1 = frame type; event_data = payload
 *   STREAM_ERROR   stream; aux1 = error code; stream is closed
 * There is no separate stream_close event in the underlying state machine:
 * RST_STREAM/STREAM_ERROR close a stream, and remote END_STREAM transitions
 * HEADERS/DATA stream state; poll anhttp2_conn_stream_state() for the state.
 *
 * The connection handle supports both receive-side feeding and the
 * send-side driver declared below: anhttp2_conn_start()/submit_* queue
 * outgoing frames (HPACK-encoded HEADERS/CONTINUATION, flow-controlled DATA,
 * SETTINGS/PING/WINDOW_UPDATE/RST_STREAM/GOAWAY/PRIORITY), automatic ACKs and
 * WINDOW_UPDATE policy is controlled by anhttp2_conn_set_auto(), and
 * anhttp2_conn_poll()/anhttp2_conn_outgoing_len() drain the byte queue.
 * Existing receive-only callers remain compatible (automatic output is only
 * queued, never written anywhere). See docs/C_API.md for the full contract.
 */
typedef enum anhttp2_feed_status {
    ANHTTP2_FEED_OK = 0,
    ANHTTP2_FEED_MORE = 1,
    ANHTTP2_FEED_CONN_ERROR = 2
} anhttp2_feed_status;

typedef enum anhttp2_event_type {
    ANHTTP2_EV_DATA = 1,
    ANHTTP2_EV_HEADERS = 2,
    ANHTTP2_EV_PRIORITY = 3,
    ANHTTP2_EV_RST_STREAM = 4,
    ANHTTP2_EV_SETTINGS = 5,
    ANHTTP2_EV_PUSH_PROMISE = 6,
    ANHTTP2_EV_PING = 7,
    ANHTTP2_EV_GOAWAY = 8,
    ANHTTP2_EV_WINDOW_UPDATE = 9,
    ANHTTP2_EV_UNKNOWN = 10,
    ANHTTP2_EV_STREAM_ERROR = 11,
    ANHTTP2_EV_STREAM_CLOSE = 12,
    ANHTTP2_EV_ALTSVC = 13,
    ANHTTP2_EV_ORIGIN = 14,
    ANHTTP2_EV_PRIORITY_UPDATE = 15
} anhttp2_event_type;

enum anhttp2_conn_options {
    ANHTTP2_OPT_STREAM_CLOSE_EVENTS = 1u << 0,
    ANHTTP2_OPT_SPLIT_COOKIE = 1u << 1
};

typedef enum anhttp2_stream_state {
    ANHTTP2_ST_IDLE = 0,
    ANHTTP2_ST_RESERVED_LOCAL = 1,
    ANHTTP2_ST_RESERVED_REMOTE = 2,
    ANHTTP2_ST_OPEN = 3,
    ANHTTP2_ST_HALF_CLOSED_LOCAL = 4,
    ANHTTP2_ST_HALF_CLOSED_REMOTE = 5,
    ANHTTP2_ST_CLOSED = 6
} anhttp2_stream_state;

typedef enum anhttp2_http2_error {
    ANHTTP2_H2_NO_ERROR = 0,
    ANHTTP2_H2_PROTOCOL_ERROR = 1,
    ANHTTP2_H2_INTERNAL_ERROR = 2,
    ANHTTP2_H2_FLOW_CONTROL_ERROR = 3,
    ANHTTP2_H2_SETTINGS_TIMEOUT = 4,
    ANHTTP2_H2_STREAM_CLOSED = 5,
    ANHTTP2_H2_FRAME_SIZE_ERROR = 6,
    ANHTTP2_H2_REFUSED_STREAM = 7,
    ANHTTP2_H2_CANCEL = 8,
    ANHTTP2_H2_COMPRESSION_ERROR = 9,
    ANHTTP2_H2_CONNECT_ERROR = 10,
    ANHTTP2_H2_ENHANCE_YOUR_CALM = 11,
    ANHTTP2_H2_INADEQUATE_SECURITY = 12,
    ANHTTP2_H2_HTTP_1_1_REQUIRED = 13
} anhttp2_http2_error;

typedef int64_t anhttp2_conn;

anhttp2_conn anhttp2_conn_new(uint64_t role, uint64_t max_frame_size,
                              uint64_t max_header_list_size,
                              uint64_t max_concurrent_streams,
                              uint64_t initial_window_size);
int64_t anhttp2_conn_set_local_setting(anhttp2_conn conn, uint64_t id,
                                       uint64_t value);
void anhttp2_conn_free(anhttp2_conn conn);
int64_t anhttp2_conn_set_local_settings(anhttp2_conn conn,
                                        uint64_t max_frame_size,
                                        uint64_t max_header_list_size,
                                        uint64_t max_concurrent_streams,
                                        uint64_t initial_window_size);
int64_t anhttp2_conn_preface(uint8_t *out, size_t cap, size_t *out_len);
int64_t anhttp2_conn_feed(anhttp2_conn conn, const uint8_t *data, size_t len,
                          uint64_t *consumed_out, uint64_t *error_code_out,
                          uint64_t *stream_id_out);

uint64_t anhttp2_conn_event_count(anhttp2_conn conn);
int64_t anhttp2_conn_event_type(anhttp2_conn conn, size_t i);
uint64_t anhttp2_conn_event_stream(anhttp2_conn conn, size_t i);
uint64_t anhttp2_conn_event_flags(anhttp2_conn conn, size_t i);
uint64_t anhttp2_conn_event_len(anhttp2_conn conn, size_t i);
uint64_t anhttp2_conn_event_aux1(anhttp2_conn conn, size_t i);
uint64_t anhttp2_conn_event_aux2(anhttp2_conn conn, size_t i);
uint64_t anhttp2_conn_event_aux3(anhttp2_conn conn, size_t i);
int64_t anhttp2_conn_event_data(anhttp2_conn conn, size_t i, uint8_t *out,
                                size_t cap, size_t *out_len);
uint64_t anhttp2_conn_event_header_count(anhttp2_conn conn, size_t i);
int64_t anhttp2_conn_event_header_name(anhttp2_conn conn, size_t i, size_t j,
                                       uint8_t *out, size_t cap,
                                       size_t *out_len);
int64_t anhttp2_conn_event_header_value(anhttp2_conn conn, size_t i, size_t j,
                                        uint8_t *out, size_t cap,
                                        size_t *out_len);
uint64_t anhttp2_conn_event_setting_count(anhttp2_conn conn, size_t i);
uint64_t anhttp2_conn_event_setting_id(anhttp2_conn conn, size_t i, size_t j);
uint64_t anhttp2_conn_event_setting_value(anhttp2_conn conn, size_t i,
                                          size_t j);
uint64_t anhttp2_conn_event_ping_opaque(anhttp2_conn conn, size_t i);
uint64_t anhttp2_conn_event_stream_user_data(anhttp2_conn conn, size_t i);
int64_t anhttp2_conn_event_data_view(anhttp2_conn conn, size_t i,
                                     const uint8_t **ptr, size_t *len);
int64_t anhttp2_conn_event_header_view(anhttp2_conn conn, size_t i, size_t j,
                                       bool is_value, const uint8_t **ptr,
                                       size_t *len);
typedef struct anhttp2_event {
    int64_t type;
    uint64_t stream;
    uint64_t flags;
    uint64_t len;
    uint64_t aux1;
    uint64_t aux2;
    uint64_t aux3;
    uint64_t user_data;
    uint64_t header_count;
    uint64_t setting_count;
} anhttp2_event;
int64_t anhttp2_conn_event_get(anhttp2_conn conn, size_t i,
                               anhttp2_event *event);
int64_t anhttp2_conn_events_get(anhttp2_conn conn, size_t start,
                                anhttp2_event *events, size_t max,
                                size_t *count_out);
int64_t anhttp2_conn_set_options(anhttp2_conn conn, uint64_t flags);
uint64_t anhttp2_conn_get_options(anhttp2_conn conn);
int64_t anhttp2_conn_stream_set_user_data(anhttp2_conn conn, uint64_t stream_id,
                                          uint64_t user_data);
uint64_t anhttp2_conn_stream_user_data(anhttp2_conn conn, uint64_t stream_id);

int64_t anhttp2_conn_stream_state(anhttp2_conn conn, uint64_t stream_id);
int64_t anhttp2_conn_peer_window(anhttp2_conn conn, uint64_t stream_id);
uint64_t anhttp2_conn_begin_stream(anhttp2_conn conn);
int64_t anhttp2_conn_window_update_local(anhttp2_conn conn,
                                         uint64_t stream_id,
                                         uint64_t increment);

/*
 * Bidirectional connection driver (send-side state machine, HPACK encoder,
 * outgoing queue, stream/flow-control bookkeeping and automatic policy).
 *
 * All functions are incremental and sans-IO: anhttp2_conn_feed() consumes
 * incoming wire bytes and anhttp2_conn_poll() / anhttp2_conn_outgoing_len()
 * drain queued outgoing frames. Callers never retain pointers returned to
 * them; every input span is copied before the call returns.
 */
typedef struct anhttp2_setting {
    uint32_t id;
    uint32_t reserved;
    uint64_t value;
} anhttp2_setting;

enum anhttp2_auto_flags {
    ANHTTP2_AUTO_SETTINGS_ACK = 1u << 0,
    ANHTTP2_AUTO_PING_ACK = 1u << 1,
    ANHTTP2_AUTO_WINDOW_UPDATE = 1u << 2,
    ANHTTP2_AUTO_GOAWAY = 1u << 3,
    ANHTTP2_AUTO_RST_STREAM = 1u << 4
};

enum anhttp2_conn_state_flags {
    ANHTTP2_CONN_STARTED = 1u << 0,
    ANHTTP2_CONN_PREFACE_QUEUED = 1u << 1,
    ANHTTP2_CONN_LOCAL_SETTINGS_SENT = 1u << 2,
    ANHTTP2_CONN_LOCAL_SETTINGS_ACKED = 1u << 3,
    ANHTTP2_CONN_PEER_SETTINGS_RECEIVED = 1u << 4,
    ANHTTP2_CONN_GOAWAY_SENT = 1u << 5,
    ANHTTP2_CONN_GOAWAY_RECEIVED = 1u << 6,
    ANHTTP2_CONN_ERROR = 1u << 7,
    ANHTTP2_CONN_SHUTDOWN_NOTICE = 1u << 8,
    ANHTTP2_CONN_SETTINGS_TIMEOUT = 1u << 9
};

/* Local/peer settings values; ids follow RFC 9113 SETTINGS_* (1..6, 8, 9). */
int64_t anhttp2_conn_set_local_settings_ex(anhttp2_conn conn,
                                           uint64_t header_table_size,
                                           uint64_t enable_push,
                                           uint64_t max_concurrent_streams,
                                           uint64_t initial_window_size,
                                           uint64_t max_frame_size,
                                           uint64_t max_header_list_size);
int64_t anhttp2_conn_set_auto(anhttp2_conn conn, uint64_t flags);
uint64_t anhttp2_conn_get_auto(anhttp2_conn conn);
uint64_t anhttp2_conn_local_setting(anhttp2_conn conn, uint64_t id);
uint64_t anhttp2_conn_peer_setting(anhttp2_conn conn, uint64_t id);
uint64_t anhttp2_conn_state_flags(anhttp2_conn conn);
int64_t anhttp2_conn_error_code(anhttp2_conn conn);
int64_t anhttp2_conn_last_error(anhttp2_conn conn);
uint64_t anhttp2_conn_settings_frames_sent(anhttp2_conn conn);
uint64_t anhttp2_conn_settings_frames_acked(anhttp2_conn conn);
int64_t anhttp2_conn_local_window(anhttp2_conn conn, uint64_t stream_id);
int64_t anhttp2_conn_queue_preface(anhttp2_conn conn);
int64_t anhttp2_conn_start(anhttp2_conn conn);

/* Outgoing control frames and SETTINGS. */
int64_t anhttp2_conn_submit_settings(anhttp2_conn conn,
                                     const anhttp2_setting *settings,
                                     size_t count);
int64_t anhttp2_conn_submit_local_settings(anhttp2_conn conn);
int64_t anhttp2_conn_submit_settings_ack(anhttp2_conn conn);
int64_t anhttp2_conn_submit_ping(anhttp2_conn conn, uint64_t opaque,
                                 bool ack);
int64_t anhttp2_conn_submit_goaway(anhttp2_conn conn,
                                   uint64_t last_stream_id,
                                   uint64_t error_code,
                                   const uint8_t *debug, size_t debug_len);
int64_t anhttp2_conn_submit_rst_stream(anhttp2_conn conn, uint64_t stream_id,
                                       uint64_t error_code);
int64_t anhttp2_conn_submit_window_update(anhttp2_conn conn,
                                          uint64_t stream_id,
                                          uint64_t increment);
int64_t anhttp2_conn_submit_priority(anhttp2_conn conn, uint64_t stream_id,
                                     bool exclusive, uint64_t dependency,
                                     uint64_t weight);
/* RFC 9218 outbound DATA scheduling: urgency 0..7 (lower first), incremental 0/1. */
int64_t anhttp2_conn_set_stream_priority(anhttp2_conn conn, uint64_t stream_id,
                                         uint64_t urgency, uint64_t incremental);
int64_t anhttp2_conn_get_stream_priority(anhttp2_conn conn, uint64_t stream_id,
                                         uint32_t *urgency_out,
                                         uint32_t *incremental_out);

/* Request/response/trailer headers and DATA submission. */
int64_t anhttp2_conn_submit_headers(anhttp2_conn conn, uint64_t stream_id,
                                    const anhttp2_header *headers,
                                    size_t count, bool end_stream);
int64_t anhttp2_conn_submit_request(anhttp2_conn conn,
                                    const anhttp2_header *headers,
                                    size_t count, bool end_stream,
                                    uint64_t *stream_id_out);
int64_t anhttp2_conn_submit_response(anhttp2_conn conn, uint64_t stream_id,
                                     const anhttp2_header *headers,
                                     size_t count, bool end_stream);
int64_t anhttp2_conn_submit_data(anhttp2_conn conn, uint64_t stream_id,
                                 const uint8_t *data, size_t len,
                                 bool end_stream);
int64_t anhttp2_conn_submit_data_padded(anhttp2_conn conn, uint64_t stream_id,
                                        const uint8_t *data, size_t len,
                                        bool end_stream, bool padded,
                                        uint64_t pad_len);
int64_t anhttp2_conn_submit_headers_padded(anhttp2_conn conn,
                                           uint64_t stream_id,
                                           const anhttp2_header *headers,
                                           size_t count, bool end_stream,
                                           bool padded, uint64_t pad_len);
int64_t anhttp2_conn_submit_push_promise(anhttp2_conn conn,
                                         uint64_t parent_stream_id,
                                         const anhttp2_header *headers,
                                         size_t count,
                                         uint64_t *promised_stream_id_out);
int64_t anhttp2_conn_submit_shutdown_notice(anhttp2_conn conn);
uint64_t anhttp2_conn_active_streams(anhttp2_conn conn);
int64_t anhttp2_conn_drain_complete(anhttp2_conn conn);
uint64_t anhttp2_conn_last_stream_id_processed(anhttp2_conn conn);
int64_t anhttp2_conn_set_settings_timeout(anhttp2_conn conn,
                                          uint64_t timeout_ms);
uint64_t anhttp2_conn_get_settings_timeout(anhttp2_conn conn);
int64_t anhttp2_conn_set_clock_ms(anhttp2_conn conn, uint64_t now_ms);
int64_t anhttp2_conn_check_settings_timeout(anhttp2_conn conn,
                                            uint64_t now_ms);

/* Extension frames: ALTSVC (0x0a), ORIGIN (0x0c), PRIORITY_UPDATE (0x10). */
typedef struct anhttp2_origin {
    const uint8_t *data;
    size_t len;
} anhttp2_origin;

int64_t anhttp2_conn_submit_altsvc(anhttp2_conn conn, uint64_t stream_id,
                                   const uint8_t *origin, size_t origin_len,
                                   const uint8_t *altsvc, size_t altsvc_len);
int64_t anhttp2_conn_submit_origin(anhttp2_conn conn,
                                   const anhttp2_origin *origins,
                                   size_t count);
int64_t anhttp2_conn_submit_priority_update(anhttp2_conn conn,
                                            uint64_t element_stream_id,
                                            const uint8_t *priority,
                                            size_t priority_len);
int64_t anhttp2_priority_parse(const uint8_t *value, size_t len,
                               uint32_t *urgency_out,
                               uint32_t *incremental_out);

/* Drain queued outgoing bytes (partial poll advances the queue). */
int64_t anhttp2_conn_poll(anhttp2_conn conn, uint8_t *out, size_t cap,
                          size_t *out_len);
uint64_t anhttp2_conn_outgoing_len(anhttp2_conn conn);

#ifdef __cplusplus
}
#endif

#endif /* ANHTTP2_H */
