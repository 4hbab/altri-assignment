/**
 * Parse the score editor's text (SC-2): "" (or only spaces) clears the score; otherwise only a
 * plain decimal is accepted ("12", "-3", "4.5", ".5", "+2"). Exponents ("1e3"), "NaN",
 * "Infinity", hex and thousands separators are refused, so what is saved is what was typed.
 */
export function parseScoreInput(raw: string): { ok: true; value: number | null } | { ok: false } {
  const text = raw.trim();
  if (text === "") return { ok: true, value: null };
  if (!/^[+-]?(\d+\.?\d*|\.\d+)$/.test(text)) return { ok: false };
  const value = Number(text);
  return Number.isFinite(value) ? { ok: true, value } : { ok: false };
}
