/**
 * The priority mutation (src/features/issues/use-issues.ts, IS-4, BONUS-2 / INT-21), run through
 * TanStack's MutationObserver as useMutation does. FE-44..46.
 */
import { MutationObserver, QueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";
import { queryKeys } from "@/lib/api/query-keys";
import type { Issue } from "@/lib/api/types";

import { setPriorityOptions } from "../use-issues";

vi.mock("@/lib/api/endpoints", () => ({ api: { setPriority: vi.fn(), issues: vi.fn() } }));
const setPriority = vi.mocked(api.setPriority);

const T = "team_lead";
const issue = (id: string, priority: number | null): Issue =>
  ({
    id,
    team_id: T,
    title: id,
    owner: { id: "u3", name: "Casey Cho" },
    priority,
    created_at: "2026-10-01T15:00:00Z",
    solved_at: null,
    resolution_note: null,
    source: null,
  }) as Issue;
const cached = (qc: QueryClient) => qc.getQueryData<Issue[]>(queryKeys.issues(T, "unsolved"));

function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}
const settle = () => new Promise((r) => setTimeout(r, 0));

afterEach(() => setPriority.mockReset());

describe("setPriorityOptions", () => {
  it("FE-44 runs one client's priority changes in order: the second is sent only after the first settles", async () => {
    const qc = new QueryClient();
    const first = deferred<Issue>();
    const second = deferred<Issue>();
    setPriority.mockImplementationOnce(() => first.promise).mockImplementationOnce(() => second.promise);
    const options = setPriorityOptions(qc, T);
    expect(options.scope).toEqual({ id: `priority-${T}` });
    const observer = new MutationObserver(qc, options);

    // Two quick changes of one select: 3 -> 5, then 5 -> 1 (expected = what the select showed).
    const a = observer.mutate({ issueId: "i3", priority: 5, expected: 3 });
    const b = observer.mutate({ issueId: "i3", priority: 1, expected: 5 });
    await settle();
    expect(setPriority).toHaveBeenCalledTimes(1);
    expect(setPriority).toHaveBeenLastCalledWith(T, "i3", 5, 3);

    first.resolve(issue("i3", 5));
    await a;
    await settle();
    expect(setPriority).toHaveBeenCalledTimes(2);
    expect(setPriority).toHaveBeenLastCalledWith(T, "i3", 1, 5);
    second.resolve(issue("i3", 1));
    await b;
  });

  it("FE-45 a stale-write 409 shows the server's current Issue in its row", async () => {
    const qc = new QueryClient();
    qc.setQueryData(queryKeys.issues(T, "unsolved"), [issue("i2", 5), issue("i3", 3)]);
    const current = issue("i3", 4);
    setPriority.mockRejectedValueOnce(new ApiError(409, "conflict", "Someone else changed this Issue's priority", { current }));
    const observer = new MutationObserver(qc, setPriorityOptions(qc, T));

    await observer.mutate({ issueId: "i3", priority: 1, expected: 3 }).catch(() => undefined);

    expect(cached(qc)).toEqual([issue("i2", 5), current]);
  });

  it("FE-46 any other refusal (e.g. INT-20's solved 409) rolls the row back to its previous value", async () => {
    const qc = new QueryClient();
    qc.setQueryData(queryKeys.issues(T, "unsolved"), [issue("i3", 3)]);
    setPriority.mockRejectedValueOnce(new ApiError(409, "conflict", "This Issue is solved; its priority can no longer change"));
    const observer = new MutationObserver(qc, setPriorityOptions(qc, T));

    await observer.mutate({ issueId: "i3", priority: 1, expected: 3 }).catch(() => undefined);

    expect(cached(qc)).toEqual([issue("i3", 3)]);
  });
});
