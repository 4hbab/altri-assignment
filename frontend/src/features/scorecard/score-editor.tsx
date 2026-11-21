"use client";

import { useEffect, useRef, useState } from "react";

/**
 * Inline score editor: a textbox labelled "Score for {name}, week of {Mon D}". Enter saves,
 * Escape (or leaving the field) cancels. An empty value clears the score.
 */
export function ScoreEditor({
  label,
  initialValue,
  onSave,
  onCancel,
}: {
  label: string;
  initialValue: string;
  onSave: (raw: string) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState(initialValue);
  const ref = useRef<HTMLInputElement>(null);
  const finished = useRef(false);

  useEffect(() => {
    ref.current?.focus();
    ref.current?.select();
  }, []);

  const finish = (save: boolean) => {
    if (finished.current) return;
    finished.current = true;
    if (save) onSave(draft);
    else onCancel();
  };

  return (
    <input
      ref={ref}
      type="text"
      inputMode="decimal"
      autoComplete="off"
      aria-label={label}
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          finish(true);
        } else if (e.key === "Escape") {
          e.preventDefault();
          finish(false);
        }
      }}
      onBlur={() => finish(false)}
      onClick={(e) => e.stopPropagation()}
      className="h-8 w-full min-w-14 rounded-md border border-ring bg-background px-2 text-right text-sm tabular-nums shadow-xs outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
    />
  );
}

/** Parse the editor text: "" clears the score; anything that is not a finite number is refused. */
export function parseScoreInput(raw: string): { ok: true; value: number | null } | { ok: false } {
  const text = raw.trim();
  if (text === "") return { ok: true, value: null };
  if (!/^[+-]?(\d+\.?\d*|\.\d+)$/.test(text)) return { ok: false };
  const value = Number(text);
  return Number.isFinite(value) ? { ok: true, value } : { ok: false };
}
