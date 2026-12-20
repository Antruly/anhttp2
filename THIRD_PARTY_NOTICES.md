# Third-party notices

anhttp2's own source is licensed under the [MIT License](LICENSE).
Third-party components retain their own licences and terms; nothing in this
repository relicenses them.

This file is an inventory with pointers, not a substitute for a licence text.
The authoritative licence for any dependency is the one distributed with it.

## Development-only references (not distributed)

The following projects are used only during development to compare behaviour or
benchmark performance. No source code from them is vendored or distributed in
this repository. The differential and benchmark harnesses in `tests/diff/` and
`tests/bench/` are written for this project and link against separately
obtained checkouts or snapshots.

| Component | Version used for validation | Location in workspace | Purpose | Licence |
| --- | --- | --- | --- | --- |
| nghttp2 | 1.72.0-DEV | `~/projects/anhttp2-refs/nghttp2` (with prebuilt `libnghttp2.a`) | Functional/compliance oracle and benchmark baseline | MIT |
| hidi | workspace snapshot | `~/projects/anhttp2-refs/hidi` | Frame parsing and connection validation reference; benchmark | Apache-2.0 |
| hpack | 1.2.2 (kelbon) | `~/projects/anhttp2-refs/hpack` | HPACK decoder/encoder oracle and benchmark | Apache-2.0 |
| verilith-h2 | 0.1.0 | `~/projects/anhttp2-refs/verilith-h2` | Formally verified frame parser oracle | MIT OR Apache-2.0 |

The Rust oracle crate under `tests/diff/verilith_oracle/` refers to the local
verilith-h2 path as a development dependency; built binaries are not committed.

## Build and test tooling

Not distributed with this repository:

| Tool | Used for | Licence |
| --- | --- | --- |
| AnLang / AnLangCode (`anlangc`, standard library) | Compiling and checking `.anl` sources | MIT |
| LLVM / clang | Native code generation and C/C++ oracle/benchmark compilation | Apache-2.0 with LLVM exceptions / Apache-2.0 |
| GNU Make, GNU libc, binutils | Build and test scripts | GPL / LGPL |
| Rust / Cargo | Building the verilith-h2 differential oracle | MIT / Apache-2.0 |
| Python 3 | Test harnesses and benchmark orchestration | PSF-2.0 |

## System libraries

Compiled test binaries link against the platform C library and math library
(`libc`, `libm`); these are not redistributed here and their licences attach to
the built binary and your distribution.
