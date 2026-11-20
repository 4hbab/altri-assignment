#!/usr/bin/env python3
"""Diff an app-produced rules report against the independent oracle.

The oracle is evaluated at the report's own "now" field, so this works for any
APP_NOW. Exit 0 on exact match, 1 with a path-by-path diff otherwise.

Usage:
    APP_NOW=2026-11-16T06:00:00Z <rules report command> > /tmp/report.json
    python3 scripts/compare_rules_report.py /tmp/report.json [--seed seed.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "oracle"))
from expected_report import DEFAULT_SEED, compute, parse_ts  # noqa: E402


def diff(expected, actual, path="$"):
    if isinstance(expected, dict) and isinstance(actual, dict):
        for k in sorted(set(expected) | set(actual)):
            if k not in actual:
                yield f"{path}.{k}: missing (expected {json.dumps(expected[k])[:120]})"
            elif k not in expected:
                yield f"{path}.{k}: unexpected key (got {json.dumps(actual[k])[:120]})"
            else:
                yield from diff(expected[k], actual[k], f"{path}.{k}")
    elif isinstance(expected, list) and isinstance(actual, list):
        if expected != actual:
            yield f"{path}: expected {expected} got {actual}"
    elif type(expected) is not type(actual) and not (
        isinstance(expected, (int, float)) and isinstance(actual, (int, float))
        and not isinstance(expected, bool) and not isinstance(actual, bool)
    ):
        yield f"{path}: type {type(expected).__name__} expected, got {type(actual).__name__} ({actual!r})"
    elif expected != actual:
        yield f"{path}: expected {expected!r} got {actual!r}"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("actual", type=Path, help="JSON printed by the app's rules report command")
    p.add_argument("--seed", type=Path, default=DEFAULT_SEED)
    args = p.parse_args()
    actual = json.loads(args.actual.read_text())
    seed = json.loads(args.seed.read_text())
    expected = compute(seed, parse_ts(actual["now"]))
    problems = list(diff(expected, actual))
    if problems:
        print(f"MISMATCH at now={actual['now']} ({len(problems)} differences):")
        for line in problems[:200]:
            print("  " + line)
        return 1
    print(f"OK rules report matches oracle at now={actual['now']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
