ANLANGC ?= /home/zwy/projects/AnLangCode/build/anlangc
ANLANG_STD ?= /home/zwy/projects/AnLangCode/anlang/lib/std
ANLANG_INCLUDE_PATH := $(ANLANG_STD)
export ANLANG_INCLUDE_PATH

CC ?= clang
CLANGXX ?= clang++
CFLAGS ?= -O2
BENCH_CFLAGS ?= -O3
BENCH_NATIVE ?= -O3 -march=native

REFS ?= /home/zwy/projects/anhttp2-refs
NGHTTP2_DIR ?= $(REFS)/nghttp2
NGHTTP2_BUILD ?= $(NGHTTP2_DIR)/build-ng
NGHTTP2_LIB := $(NGHTTP2_BUILD)/lib/libnghttp2.a
NGHTTP2_INCS := -I$(NGHTTP2_DIR)/lib/includes -I$(NGHTTP2_BUILD)/lib/includes \
                -I$(NGHTTP2_DIR)/lib -I$(NGHTTP2_BUILD)
HIDI_DIR ?= $(REFS)/hidi
HPACK_DIR ?= $(REFS)/hpack
BOOST_INC ?= $(REFS)/boost/usr/include
HIDI_INCS := -I$(HIDI_DIR)/include -I$(HIDI_DIR)/src -I$(HPACK_DIR)/include \
             -I$(BOOST_INC) -I$(REFS)/kelcoro/include -I$(REFS)/AnyAny/include \
             -I$(REFS)/logic_guards/include -I$(REFS)/strswitch/include
HIDI_CPP_SRCS := $(HPACK_DIR)/src/decoder.cpp $(HPACK_DIR)/src/dynamic_table.cpp \
                 $(HPACK_DIR)/src/huffman.cpp $(HPACK_DIR)/src/static_table.cpp \
                 $(HIDI_DIR)/src/h2protocol.cpp
HIDI_OBJ_DIR := $(CURDIR)/build/hidi_obj
HIDI_OBJS := $(patsubst %.cpp,$(HIDI_OBJ_DIR)/%.o,$(notdir $(HIDI_CPP_SRCS)))
HIDI_STD := -std=c++20 -O3 -march=native -ffunction-sections -fdata-sections $(HIDI_INCS)
HIDI_LINK := -Wl,--gc-sections
VERILITH_DIR ?= $(REFS)/verilith-h2
VERILITH_TARGET := $(CURDIR)/build/cargo-diff
CARGO ?= cargo

CPU ?= native
BUILD := build
LIBSRC := src/capi.anl src/model.anl src/tables.anl src/huffman.anl \
          src/frame.anl src/hpack.anl src/http.anl src/conn.anl

.PHONY: all prepare check build build-baseline build-diff build-bench \
        test diff-test split-test bench lib capi-smoke capi-test \
        capi-driver-test capi-feature-test capi-leak-test bench-capi bench-flow build-flow-bench h2spec-test clean

all: build

prepare:
	@mkdir -p $(BUILD) $(HIDI_OBJ_DIR)

check:
	$(ANLANGC) check src/main.anl
	@for f in src/model.anl src/util.anl src/tables.anl src/huffman.anl \
	          src/frame.anl src/hpack.anl src/http.anl src/conn.anl; do \
	  $(ANLANGC) check $$f || exit 1; done
	$(ANLANGC) check src/capi.anl
	@if [ -f tests/logic_test.anl ]; then $(ANLANGC) check tests/logic_test.anl; fi
	@if [ -f tests/bench/bench_anhttp2.anl ]; then $(ANLANGC) check tests/bench/bench_anhttp2.anl; fi

build: prepare
	$(ANLANGC) build --cpu $(CPU) src/main.anl -o $(BUILD)/anhttp2
	@if [ -f tests/logic_test.anl ]; then $(ANLANGC) build --cpu $(CPU) tests/logic_test.anl -o $(BUILD)/logic_test; fi
	@if [ -f tests/bench/bench_anhttp2.anl ]; then $(ANLANGC) build --cpu $(CPU) tests/bench/bench_anhttp2.anl -o $(BUILD)/bench_anhttp2; fi

build-baseline: prepare
	$(ANLANGC) build --cpu baseline src/main.anl -o $(BUILD)/anhttp2_baseline
	@if [ -f tests/bench/bench_anhttp2.anl ]; then $(ANLANGC) build --cpu baseline tests/bench/bench_anhttp2.anl -o $(BUILD)/bench_anhttp2_baseline; fi

build-diff: prepare
	$(CC) $(CFLAGS) $(NGHTTP2_INCS) tests/diff/nghttp2_oracle.c $(NGHTTP2_LIB) -lm -o $(BUILD)/nghttp2_oracle
	@for f in $(HIDI_CPP_SRCS); do \
	  b=$$(basename $$f .cpp); \
	  if [ ! -f $(HIDI_OBJ_DIR)/$$b.o ] || [ $$f -nt $(HIDI_OBJ_DIR)/$$b.o ]; then \
	    $(CLANGXX) $(HIDI_STD) -c $$f -o $(HIDI_OBJ_DIR)/$$b.o || exit 1; \
	  fi; \
	done
	@if [ ! -f $(HIDI_OBJ_DIR)/hidi_oracle.o ] || [ tests/diff/hidi_oracle.cpp -nt $(HIDI_OBJ_DIR)/hidi_oracle.o ]; then \
	  $(CLANGXX) $(HIDI_STD) -c tests/diff/hidi_oracle.cpp -o $(HIDI_OBJ_DIR)/hidi_oracle.o || exit 1; \
	fi
	$(CLANGXX) $(HIDI_LINK) $(HIDI_OBJ_DIR)/hidi_oracle.o $(HIDI_OBJS) -o $(BUILD)/hidi_oracle
	CARGO_TARGET_DIR=$(VERILITH_TARGET) $(CARGO) build --release --offline \
	  --manifest-path tests/diff/verilith_oracle/Cargo.toml

build-bench: prepare
	$(CC) $(CFLAGS) $(NGHTTP2_INCS) tests/bench/nghttp2_gen.c $(NGHTTP2_LIB) -lm -o $(BUILD)/nghttp2_gen
	$(CC) $(BENCH_CFLAGS) $(NGHTTP2_INCS) tests/bench/bench_nghttp2.c $(NGHTTP2_LIB) -lm -o $(BUILD)/bench_nghttp2
	$(CC) $(BENCH_NATIVE) $(NGHTTP2_INCS) tests/bench/bench_nghttp2.c $(NGHTTP2_LIB) -lm -o $(BUILD)/bench_nghttp2_native
	@for f in $(HIDI_CPP_SRCS); do \
	  b=$$(basename $$f .cpp); \
	  if [ ! -f $(HIDI_OBJ_DIR)/$$b.o ] || [ $$f -nt $(HIDI_OBJ_DIR)/$$b.o ]; then \
	    $(CLANGXX) $(HIDI_STD) -c $$f -o $(HIDI_OBJ_DIR)/$$b.o || exit 1; \
	  fi; \
	done
	@if [ ! -f $(HIDI_OBJ_DIR)/bench_hidi.o ] || [ tests/bench/bench_hidi.cpp -nt $(HIDI_OBJ_DIR)/bench_hidi.o ]; then \
	  $(CLANGXX) $(HIDI_STD) -c tests/bench/bench_hidi.cpp -o $(HIDI_OBJ_DIR)/bench_hidi.o || exit 1; \
	fi
	$(CLANGXX) $(HIDI_LINK) $(HIDI_OBJ_DIR)/bench_hidi.o $(HIDI_OBJS) -o $(BUILD)/bench_hidi
	$(ANLANGC) build --cpu native tests/bench/bench_anhttp2.anl -o $(BUILD)/bench_anhttp2
	$(ANLANGC) build --cpu baseline tests/bench/bench_anhttp2.anl -o $(BUILD)/bench_anhttp2_baseline
	$(ANLANGC) build --cpu native src/main.anl -o $(BUILD)/anhttp2

lib: $(BUILD)/libanhttp2.so

$(BUILD)/libanhttp2.so: $(LIBSRC) include/anhttp2.h | prepare
	$(ANLANGC) build --shared src/capi.anl -o $@

capi-smoke: build lib
	python3 tests/capi_smoke.py

capi-test: capi-smoke capi-driver-test capi-feature-test capi-leak-test
	@if command -v $(CC) >/dev/null 2>&1; then \
		$(CC) -std=c11 -O2 -Wall -Wextra -Werror -Iinclude tests/capi_c_smoke.c \
			-L$(BUILD) -lanhttp2 -Wl,-rpath,'$$ORIGIN' -o $(BUILD)/capi_c_smoke && \
		./$(BUILD)/capi_c_smoke; \
	else \
		echo "capi-test: C compiler '$(CC)' not found; skipped C smoke"; \
	fi

capi-driver-test: lib
	python3 tests/capi_driver_smoke.py
	@if command -v $(CC) >/dev/null 2>&1; then \
		$(CC) -std=c11 -O2 -Wall -Wextra -Werror -Iinclude \
			tests/capi_c_driver_smoke.c -L$(BUILD) -lanhttp2 \
			-Wl,-rpath,'$$ORIGIN' -o $(BUILD)/capi_c_driver_smoke && \
		./$(BUILD)/capi_c_driver_smoke; \
	else \
		echo "capi-driver-test: C compiler '$(CC)' not found; skipped C driver smoke"; \
	fi

capi-feature-test: lib
	python3 tests/capi_feature_smoke.py
	@if command -v $(CC) >/dev/null 2>&1; then \
		$(CC) -std=c11 -O2 -Wall -Wextra -Werror -Iinclude \
			tests/capi_c_feature_smoke.c -L$(BUILD) -lanhttp2 \
			-Wl,-rpath,'$$ORIGIN' -o $(BUILD)/capi_c_feature_smoke && \
		./$(BUILD)/capi_c_feature_smoke; \
	else \
		echo "capi-feature-test: C compiler '$(CC)' not found; skipped C smoke"; \
	fi

capi-leak-test: lib
	$(CC) -std=c11 -O2 -Wall -Wextra -Werror -Iinclude tests/capi_leak_test.c \
		-L$(BUILD) -lanhttp2 -Wl,-rpath,'$$ORIGIN' -o $(BUILD)/capi_leak_test
	./$(BUILD)/capi_leak_test

build-flow-bench: lib prepare
	$(CC) -std=c11 -O3 -Iinclude $(NGHTTP2_INCS) tests/bench/bench_flow.c \
		-L$(BUILD) -lanhttp2 $(NGHTTP2_LIB) -lm -Wl,-rpath,'$$ORIGIN' \
		-o $(BUILD)/bench_flow

bench-flow: build-flow-bench
	python3 tests/bench/run_flow_bench.py

h2spec-test: lib
	H2SPEC="$${H2SPEC:-/tmp/h2spec}" ./tests/h2spec_test.sh

bench-capi: lib prepare
	$(CC) -O3 -g -fno-ipa-cp -fno-ipa-cp-clone -Iinclude tests/bench/bench_capi.c \
		-L$(BUILD) -lanhttp2 -Wl,-rpath,'$$ORIGIN' -o $(BUILD)/bench_capi
	@if [ ! -f tests/bench/messages.bin ]; then \
		python3 tests/bench/messages.py tests/bench/messages.bin || exit 1; \
	fi
	python3 tests/bench/bench_capi.py

test: build build-diff
	./tests/run_tests.sh

diff-test: build build-diff
	./tests/diff_test.sh

split-test: build
	./tests/split_test.sh

bench: build build-bench
	./tests/bench/run_bench.sh

clean:
	rm -rf $(BUILD) tests/diff/target tests/bench/target
