# Security Policy

## Supported versions

Security fixes are provided for the latest state of `master` (and the default
branch of the repository's upstream). anhttp2 is pre-1.0; until the first
tagged release, fixes land on the default branch. Upgrade before reporting a
problem that may already have been resolved.

## Reporting a vulnerability

Do not disclose vulnerabilities in a public issue.

Use **Report a vulnerability** in the repository's **Security** tab to submit a
report privately, or contact the maintainer through the repository's listed
security contact. Include:

- the affected revision;
- operating system and architecture;
- the affected component (`frame.anl`, `hpack.anl`, `huffman.anl`, `http.anl`,
  `conn.anl`, or the test CLI);
- impact, the exact input bytes that reproduce it, and any suggested mitigation;
- whether the issue is a crash/hang, out-of-bounds/alias bug, decompression or
  flow-control bypass, or a deviation from the documented RFC/nghttp2 rules.

Remove credentials, tokens, private paths and unintended personal data from logs
and sample inputs.

The maintainer will acknowledge the report, assess its scope, and coordinate
remediation and disclosure timing with the reporter.

## Security boundary

anhttp2 is a sans-IO parser library, not a server or sandbox.

- **Inputs are untrusted bytes.** Parsing must be memory-safe and terminate on
  adversarial, truncated or malformed HTTP/2 frames and HPACK blocks. The
  differential corpora, split tests and fuzz tests cover malformed frames,
  truncated prefixes, integer/string overflows, invalid Huffman padding/EOS,
  index errors, table-size updates and flow-control overflows.
- **No I/O.** The library never reads sockets, allocates unbounded per-connection
  cell state from peer data without limits, or runs an event loop. Callers own
  sockets, timers and outbound serialisation.
- **Limits are caller-configured.** `conn_new_ex` and `conn_set_local_settings`
  configure maximum frame size, header list size, initial window and concurrent
  streams. Callers should still bound total input and connection lifetime.
- **Not audited.** The project is pre-1.0 and has not undergone a third-party
  security audit. Do not rely on it for safety-critical deployments without
  your own review and validation.
