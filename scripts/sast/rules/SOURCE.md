# Source of the vendored SAST rules

`upstream/` is a copy of selected rule files, not OMES code. Do not edit it by
hand; to change the subset or the commit, follow
[docs/ci.md](../../../docs/ci.md) section 11.

- Repository: https://github.com/opengrep/opengrep-rules (archived upstream)
- Commit: `f1d2b562b414783763fd02a6ed2736eaed622efa` (committed 2025-01-26T16:41:13+01:00)
- Copied on: 2026-11-30
- License: Commons Clause condition + LGPL 2.1; the upstream `LICENSE` is kept in full next to this file. The Commons Clause withholds the right to *sell* the software; using the rules in this project's own CI is not restricted. Listed in [THIRD_PARTY_NOTICES.md](../../../THIRD_PARTY_NOTICES.md).
- Copied: every rule file (`*.yaml` and `*.yml`, never the `*.test.*` / `*.fixed.*` fixtures) under these upstream directories, which are the security-relevant subsets for this repository (bash and Python scripts, the browser JavaScript of `ui/control-center`, and GitHub Actions workflows):
  - `bash/curl`, `bash/lang/security`
  - `python/lang/security`, `python/requests/security`, `python/cryptography`, `python/jinja2`, `python/sh`, `python/docker`
  - `javascript/browser`, `javascript/lang/security`, `javascript/audit`, `javascript/node-crypto`, `javascript/shelljs`, `javascript/jquery`
  - `yaml/github-actions`
- Not used: Semgrep Registry rules (`p/...`), the correctness / best-practice / maintainability rule families, framework rules for frameworks this repository does not use (Django, Flask, Express, ...), and `python/jwt` (the repository uses no JWT library, and its rule files embed example credentials that secret scanners report).
- Rules owned by this repository are in `local/` and are not part of the copy.
