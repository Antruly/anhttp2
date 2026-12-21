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

#ifdef __cplusplus
}
#endif

#endif /* ANHTTP2_H */
