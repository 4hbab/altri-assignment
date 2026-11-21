/**
 * Client-side checks that mirror the server's input limits (contracts.md section 4: titles are
 * 1–200 characters after trimming, notes 1–2000). They only give faster feedback; the server
 * validates again and its 422 message is shown if it disagrees.
 */
export const TITLE_MAX = 200;
export const NOTE_MAX = 2000;

/** Length in Unicode code points, as the server counts characters. */
const length = (text: string) => Array.from(text).length;

export function titleError(raw: string): string | null {
  const title = raw.trim();
  if (title === "") return "Title is required";
  const n = length(title);
  if (n > TITLE_MAX) return `Title must be ${TITLE_MAX} characters or fewer (it is ${n}).`;
  return null;
}

export function noteError(raw: string): string | null {
  const note = raw.trim();
  if (note === "") return "A note is required";
  const n = length(note);
  if (n > NOTE_MAX) return `The note must be ${NOTE_MAX} characters or fewer (it is ${n}).`;
  return null;
}
