/* C11 smoke for new full-feature C ABI symbols and struct layouts. */
#include "anhttp2.h"

#include <stddef.h>
#include <stdio.h>
#include <string.h>

static int checks = 0;
#define CHECK(cond, what)                                                    \
    do {                                                                     \
        checks++;                                                            \
        if (!(cond)) {                                                       \
            fprintf(stderr, "capi_c_feature_smoke FAIL: %s (line %d)\n",     \
                    (what), __LINE__);                                       \
            return 1;                                                        \
        }                                                                    \
    } while (0)

int main(void) {
    CHECK(sizeof(anhttp2_origin) == 16, "origin struct size");
    CHECK(offsetof(anhttp2_origin, data) == 0 &&
              offsetof(anhttp2_origin, len) == 8, "origin offsets");
    uint32_t u = 99, inc = 99;
    const char *pv = "u=1, i";
    CHECK(anhttp2_priority_parse((const uint8_t *)pv, strlen(pv), &u, &inc) ==
              0 && u == 1 && inc == 1, "priority parse");
    CHECK(anhttp2_priority_parse((const uint8_t *)"", 0, &u, &inc) == 0 &&
              u == 3 && inc == 0, "priority default");
    CHECK(anhttp2_priority_parse((const uint8_t *)"u=9", 3, &u, &inc) < 0,
          "priority invalid");
    anhttp2_conn cli = anhttp2_conn_new(ANHTTP2_ROLE_CLIENT, 16384, 65536,
                                        100, 65535);
    anhttp2_conn srv = anhttp2_conn_new(ANHTTP2_ROLE_SERVER, 16384, 65536,
                                        100, 65535);
    CHECK(cli > 0 && srv > 0, "conn new");
    CHECK(anhttp2_conn_set_options(cli, ANHTTP2_OPT_STREAM_CLOSE_EVENTS) ==
              0 && anhttp2_conn_get_options(cli) == 1, "options");
    CHECK(anhttp2_conn_set_options(cli, ANHTTP2_OPT_SPLIT_COOKIE) == 0 &&
              anhttp2_conn_get_options(cli) == 2, "split cookie option");
    CHECK(anhttp2_conn_set_auto(cli, 31) == 0 &&
              anhttp2_conn_get_auto(cli) == 31, "auto rst flag");
    CHECK(anhttp2_conn_set_stream_priority(cli, 1, 0, 0) < 0 &&
              anhttp2_conn_get_stream_priority(cli, 1, &u, &inc) < 0 &&
              anhttp2_conn_set_stream_priority(cli, 1, 8, 0) < 0,
          "priority scheduling rejects invalid/unknown stream");
    CHECK(anhttp2_conn_set_local_setting(srv, 8, 1) == 0 &&
              anhttp2_conn_local_setting(srv, 8) == 1, "setting 8");
    CHECK(anhttp2_conn_set_local_setting(srv, 8, 2) == -101,
          "setting 8 range");
    CHECK(anhttp2_conn_get_settings_timeout(cli) == 0 &&
              anhttp2_conn_set_settings_timeout(cli, 500) == 0 &&
              anhttp2_conn_get_settings_timeout(cli) == 500, "timeout conf");
    CHECK(anhttp2_conn_set_clock_ms(cli, 10) == 0, "clock");
    CHECK(anhttp2_conn_start(cli) == 0, "start");
    CHECK(anhttp2_conn_last_stream_id_processed(cli) == 0 &&
              anhttp2_conn_active_streams(cli) == 0 &&
              anhttp2_conn_drain_complete(cli) == 0, "state getters");
    CHECK(anhttp2_conn_submit_shutdown_notice(cli) == 0 &&
              anhttp2_conn_state_flags(cli) & ANHTTP2_CONN_SHUTDOWN_NOTICE,
          "shutdown notice");
    CHECK(anhttp2_conn_drain_complete(cli) == 1, "drain complete no streams");
    anhttp2_conn_free(cli);
    anhttp2_conn_free(srv);
    printf("capi_c_feature_smoke: %d checks PASS\n", checks);
    return 0;
}
