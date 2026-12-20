# Governance

anhttp2 is a small project with a deliberately simple decision process. This
document says who decides what, and what evidence a decision needs.

## Roles

**Maintainer.** Merges to the default branch, publishes releases, and holds the
final say on protocol semantics, the compliance whitelist and benchmark scope.
The maintainer is the only role that can approve a change to the whitelist,
error classification or a new external dependency.

**Contributor.** Anyone who opens an issue, a design discussion or a pull
request. Contributors do not need permission to propose; the proposal gate is on
integration, not on discussion.

There is currently one maintainer (Antruly). Contributors who have landed
several substantive changes and demonstrated the judgment described under
Decision standards may be invited to become maintainers.

## Where a change belongs

| Kind of change | Repository |
| --- | --- |
| anhttp2 frame/HPACK/HTTP-semantics/connection library, tests, benchmarks and repository rules | This repository |
| AnLang language syntax/semantics, standard library, compiler (`anlangc`), LLVM backend | [Antruly/AnLangCode](https://github.com/Antruly/AnLangCode) / [Antruly/AnLang](https://github.com/Antruly/AnLang) |

The AnLang compiler and standard library are external inputs consumed as a
toolchain snapshot or checkout. anhttp2 must not modify the compiler to make a
test or benchmark pass; missing primitives are documented as limitations.

## Decision process

| Decision | Process |
| --- | --- |
| Bug fix, documentation, test | A pull request; maintainer reviews and merges. |
| New protocol feature or API change | A pull request with logic, RFC-vector, differential and split evidence. |
| New whitelist category or compliance rule change | A design discussion, RFC citation, and a matching update to `docs/COMPLIANCE.md`. |
| New external dependency or benchmark tool | A design discussion and an explicit maintainer scope decision; development-only references must not be vendored. |

## Decision standards

A change is accepted when:

- tests and documentation are updated in the same change;
- no test is weakened or removed to make the change pass;
- new behaviour cites RFC 9113 / RFC 7541 (or nghttp2 behaviour) and has a test;
- differential results are recorded and any new whitelist entry is justified;
- benchmark methodology is unchanged unless agreed, and improvements are
  reported honestly (including workloads that did not improve).

Project changes are made by pull request. Direct pushes to the default branch
are reserved for release/version metadata.
