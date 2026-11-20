# Vendored: cloudflare/security-audit-skill

- Source: https://github.com/cloudflare/security-audit-skill (`skills/security-audit/`)
- Commit: `c1c8a8c1471069fb0e188eeaff69b8e8db6564a8` (2026-09-14)
- License: MIT, Copyright (c) 2025-2026 Cloudflare, Inc. (see `LICENSE` in this directory)
- Local changes: none. Files are copied verbatim; only `LICENSE` and this file were added.

## How this project uses it

- **Per-change reviews** use the skill's *guidance mode* through the `security-reviewer` subagent
  (`.claude/agents/security-reviewer.md`), scoped to the diff and to this project's threat model.
- **Milestone audits** use *full audit mode*. Full mode coordinates its own sub-agents, and Claude Code
  subagents cannot spawn further subagents, so a full audit must be started from the **main session**
  ("run a full security audit of this repo using the security-audit skill, output to `.security-audit/run-N`").
  `.security-audit/` is git-ignored, which satisfies the skill's rule that an in-repo output directory must be ignored by version control.

To update: re-copy `skills/security-audit/` from upstream and change the commit above.
