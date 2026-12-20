#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
./build/logic_test
if [ -f tests/rfc_test.py ]; then python3 tests/rfc_test.py; fi
if [ -f tests/diff_test.py ]; then python3 tests/diff_test.py; fi
if [ -f tests/split_test.py ]; then python3 tests/split_test.py; fi
if [ -f tests/fuzz_test.py ]; then python3 tests/fuzz_test.py; fi
