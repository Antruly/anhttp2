# Disclaimer

## Responsible use

anhttp2 is an HTTP/2 frame, HPACK and connection state-machine library for
lawful software development: building servers, proxies, gateways, test harnesses
and protocol tooling you own or are authorised to work on.

The project does not support and will not help with:

- building malware or tooling whose purpose is to attack, deceive, or degrade
  another system;
- bypassing authentication, access controls, or transport security on systems
  you do not control;
- using the parser to construct protocol-desynchronisation or request-smuggling
  attacks against third-party systems;
- violating the licences of development references (nghttp2, hidi, hpack,
  verilith-h2) or other libraries you use.

## User responsibility

You decide what input you parse and what you do with the verdict or events.
anhttp2 parses frames, decodes HPACK header blocks, validates HTTP semantics
and drives a sans-IO connection state machine. It does not open sockets, enforce
application policy, schedule retransmissions or guarantee that a peer honours
its advertised limits. Callers should bound inputs, connection lifetime and send
queues, and treat the library output as one component of a complete HTTP/2
implementation.

The project is pre-1.0. It is tested on Linux (`x86_64`) with the toolchains
described in the README, but it is not audited for every platform, ABI or
workload. Do not rely on it for safety-critical or regulated deployments without
your own review and validation.

## Benchmarks and claims

Benchmark numbers in `docs/BENCHMARKS.md` are measured on one machine with
specific compiler/toolchain versions, inputs and harness rules. They describe
that measurement, not a guarantee for every workload. Where performance targets
are not reached, the remaining gap and its evidence are documented rather than
hidden by changing the benchmark methodology.

## No warranty

The software is provided under the [MIT License](LICENSE), without warranty of
any kind. See the licence for the full terms.
