# Altri assessment: L10 meeting app

A Ninety (EOS edition) style Level 10 meeting app: Scorecard → Issues (IDS) → To-Dos, run live across browsers.
Stack: Next.js + TypeScript + shadcn/ui + Tailwind · FastAPI · Postgres.

> **Status: verification scaffolding only. The app is not built yet.** This README will be replaced by the final ≤2-page submission README (DOC-1).

## What's here so far
| Path | Purpose |
|---|---|
| `docs/HANDOFF.md` | Start here: status, decisions, environment, step-by-step implementation plan |
| `docs/brief/` | The original assessment brief (docx + Markdown) and starter README (rules report format) |
| `docs/requirements.md` | Requirements with IDs, our interpretations (INT-*), and the traps planted in the seed data |
| `docs/verification/` | Verification strategy, test plan (rule/API/DB/report cases), Playwright E2E spec list |
| `tests/oracle/` | Independent rules oracle and its self-test |
| `tests/fixtures/expected_rules_report.default.json` | Answer key at the default `APP_NOW` |
| `scripts/verify.sh` | Single verification gate (`--strict` before submitting) |
| `scripts/compare_rules_report.py` | Diffs the app's rules report against the oracle at any `APP_NOW` |
| `.claude/agents/` | Subagents: `implementor`, `code-reviewer`, `security-reviewer` |
| `.claude/skills/security-audit/` | Vendored [cloudflare/security-audit-skill](https://github.com/cloudflare/security-audit-skill) (MIT) |
| `seed.json` | Seed data |

## Quick check
```
python3 tests/oracle/test_oracle.py
scripts/verify.sh
```
