# Vendored: Yeachan-Heo/oh-my-claudecode `ai-slop-cleaner`

- Source: https://github.com/Yeachan-Heo/oh-my-claudecode (`skills/ai-slop-cleaner/`)
- Commit: `dec7e4188c0e3de6b92fb3d734ee5c95326021ed` (2026-11-11)
- License: MIT, Copyright (c) 2025 Yeachan Heo (see `LICENSE` in this directory)
- Local changes: none. `SKILL.md` is copied verbatim; only `LICENSE` and this file were added.

## How this project uses it

- Finds and removes dead code, duplicate logic, needless abstraction and other "AI slop"
  without changing behavior. Deletion first, behavior locked by tests.
- **Default scope is the branch delta.** For a whole-repo sweep, say so explicitly
  (e.g. "deslop the whole repo with `--review`"), as the skill requires.
- **`--review`** is a reviewer-only pass that reports findings and edits nothing. Any fixes then go through the
  normal slice loop in `CLAUDE.md` (implementor → code-reviewer + security-reviewer → `scripts/verify.sh` → commit).
- References to "OMC" and "Ralph" are upstream workflow names and do not apply here.
- Project hard rules still win. Never "simplify" away the injectable clock, `America/Chicago` math,
  `ROUND_HALF_UP`, DB constraints, per-team authorization, or test-only endpoint gating. Never edit `tests/oracle/` or `tests/fixtures/`.

To update: re-copy `skills/ai-slop-cleaner/` from upstream and change the commit above.
