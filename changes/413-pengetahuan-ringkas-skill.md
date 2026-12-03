---
issue: 413
type: added
---
Contributor tooling: a repo-local agent skill (`.claude/skills/pengetahuan-ringkas/`) and an `AGENTS.md` section tell coding agents to read a graphify knowledge-graph map before opening many files, and to verify every claim against the cited source file. The code graph exceeds the 10 MB commit limit, so it is built locally (`graphify update .`) and git-ignored; `graphify-out/STATUS.md` records the local-only mode. No change to OMES runtime behaviour or the `omes graphify` commands.
