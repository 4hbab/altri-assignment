/**
 * The score write mutation (src/features/scorecard/use-scorecard.ts, BONUS-2 / INT-21), run through
 * TanStack's MutationObserver as useMutation does. FE-42, FE-43.
 */
import { MutationObserver, QueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";
import { queryKeys } from "@/lib/api/query-keys";
import type { Cell, Scorecard } from "@/lib/api/types";

import { updateScoreOptions } from "../use-scorecard";

vi.mock("@/lib/api/endpoints", () => ({ api: { putScore: vi.fn(), scorecard: vi.fn() } }));
const putScore = vi.mocked(api.putScore);

const T = "team_lead";
const cell = (value: number | null, status: Cell["status"]): Cell => ({
  measurable_id: "m1",
  week_start: "2026-11-09",
  value,
  status,
});
const scorecard = (c: Cell): Scorecard =>
  ({
    weeks: ["2026-11-09"],
    current_week: "2026-11-09",
    last_closed_week: "2026-11-02",
    measurables: [{ id: "m1", name: "New deals closed", unit: "count", owner: { id: "u2", name: "Blake" }, goal: { type: "at_least", value: 10 }, cells: [c] }],
  }) as Scorecard;
const shownCell = (qc: QueryClient) => qc.getQueryData<Scorecard>(queryKeys.scorecard(T))?.measurables[0]?.cells[0];

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}
const settle = () => new Promise((r) => setTimeout(r, 0));

afterEach(() => putScore.mockReset());

describe("updateScoreOptions", () => {
  it("FE-42 runs one client's score writes in order: the second is sent only after the first settles", async () => {
    const qc = new QueryClient();
    const first = deferred<Cell>();
    const second = deferred<Cell>();
    putScore.mockImplementationOnce(() => first.promise).mockImplementationOnce(() => second.promise);
    const options = updateScoreOptions(qc, T);
    expect(options.scope).toEqual({ id: `score-${T}` });
    const observer = new MutationObserver(qc, options);

    const a = observer.mutate({ measurableId: "m1", week: "2026-11-09", value: 12, seen: null });
    const b = observer.mutate({ measurableId: "m1", week: "2026-11-09", value: 9, seen: 12 });
    await settle();
    expect(putScore).toHaveBeenCalledTimes(1);
    expect(putScore).toHaveBeenLastCalledWith(T, "m1", "2026-11-09", { value: 12, expected: null });

    first.resolve(cell(12, "on_track"));
    await a;
    await settle();
    expect(putScore).toHaveBeenCalledTimes(2);
    expect(putScore).toHaveBeenLastCalledWith(T, "m1", "2026-11-09", { value: 9, expected: 12 });
    second.resolve(cell(9, "off_track"));
    await b;
  });

  it("FE-43 a stale-write 409 shows the server's current cell, not the typed or the old value", async () => {
    const qc = new QueryClient();
    qc.setQueryData(queryKeys.scorecard(T), scorecard(cell(null, "pending")));
    const current = cell(12, "on_track");
    putScore.mockRejectedValueOnce(new ApiError(409, "conflict", "Someone else changed this score", { current }));
    const observer = new MutationObserver(qc, updateScoreOptions(qc, T));

    await observer.mutate({ measurableId: "m1", week: "2026-11-09", value: 9, seen: null }).catch(() => undefined);

    expect(shownCell(qc)).toEqual(current);
  });
});
