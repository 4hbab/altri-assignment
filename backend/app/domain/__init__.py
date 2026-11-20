"""Pure domain rules: company-time math, half-up rounding and the business rules RULE-1..7.

Nothing in this package reads the clock, touches the database or does I/O. Callers pass `now`,
`today` and `tz` explicitly (docs/contracts.md section 2).
"""
