ANLANGC ?= /home/zwy/projects/anhttp2-refs/toolchain/anlangc
ANLANG_STD ?= /home/zwy/projects/anhttp2-refs/toolchain/std
ANLANG_INCLUDE_PATH := $(ANLANG_STD)
export ANLANG_INCLUDE_PATH

CC ?= clang
CLANGXX ?= clang++
CFLAGS ?= -O2
BENCH_CFLAGS ?= -O3
BENCH_NATIVE ?= -O3 -march=native
NGHTTP2_DIR ?= /home/zwy/projects/anhttp2-refs/nghttp2
HIDI_DIR ?= /home/zwy/projects/anhttp2-refs/hidi
HPACK_DIR ?= /home/zwy/projects/anhttp2-refs/hpack
BOOST_INC ?= /home/zwy/projects/anhttp2-refs/boost/usr/include
VERILITH_DIR ?= /home/zwy/projects/anhttp2-refs/verilith-h2
CARGO ?= cargo

CPU ?= native
BUILD := build

.PHONY: all prepare check build build-baseline test diff-test split-test bench clean

all: build

prepare:
	@mkdir -p $(BUILD)

check:
	$(ANLANGC) check src/main.anl
	@if [ -f tests/logic_test.anl ]; then $(ANLANGC) check tests/logic_test.anl; fi

build: prepare
	$(ANLANGC) build --cpu $(CPU) src/main.anl -o $(BUILD)/anhttp2
	@if [ -f tests/logic_test.anl ]; then $(ANLANGC) build --cpu $(CPU) tests/logic_test.anl -o $(BUILD)/logic_test; fi
	@if [ -f tests/bench/bench_anhttp2.anl ]; then $(ANLANGC) build --cpu $(CPU) tests/bench/bench_anhttp2.anl -o $(BUILD)/bench_anhttp2; fi

build-baseline: prepare
	$(ANLANGC) build --cpu baseline src/main.anl -o $(BUILD)/anhttp2_baseline
	@if [ -f tests/bench/bench_anhttp2.anl ]; then $(ANLANGC) build --cpu baseline tests/bench/bench_anhttp2.anl -o $(BUILD)/bench_anhttp2_baseline; fi

test: build
	./tests/run_tests.sh

diff-test: build
	./tests/diff_test.sh

split-test: build
	./tests/split_test.sh

bench: build
	./tests/bench/run_bench.sh

clean:
	rm -rf $(BUILD) tests/diff/target tests/bench/target
