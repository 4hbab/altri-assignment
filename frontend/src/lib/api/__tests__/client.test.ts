/**
 * Unit tests for the API client (src/lib/api/client.ts): headers on writes, bodiless writes,
 * and parsing of the error envelope (docs/contracts.md section 1).
 */
import { describe, expect, it } from "vitest";
import { ApiError, apiPath, apiRequest, errorMessage, staleCurrent, type FetchLike } from "../client";

function recorder(response: Response): { fetch: FetchLike; calls: Array<{ url: string; init: RequestInit }> } {
  const calls: Array<{ url: string; init: RequestInit }> = [];
  return {
    calls,
    fetch: async (url, init) => {
      calls.push({ url, init });
      return response;
    },
  };
}

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("apiRequest", () => {
  it("sends JSON with Content-Type on a write that has a body", async () => {
    const r = recorder(json(200, { id: "i1" }));
    const res = await apiRequest("PATCH", "/api/teams/t/issues/i1", { priority: 5 }, r.fetch);
    expect(res).toEqual({ status: 200, data: { id: "i1" } });
    expect(r.calls[0]?.init.method).toBe("PATCH");
    expect(r.calls[0]?.init.headers).toEqual({ "Content-Type": "application/json" });
    expect(r.calls[0]?.init.body).toBe('{"priority":5}');
    expect(r.calls[0]?.init.credentials).toBe("same-origin");
  });

  it("sends no body and no Content-Type on a bodiless POST", async () => {
    const r = recorder(json(201, { id: "mt" }));
    const res = await apiRequest("POST", "/api/teams/t/meetings", undefined, r.fetch);
    expect(res.status).toBe(201);
    expect(r.calls[0]?.init.body).toBeUndefined();
    expect(r.calls[0]?.init.headers).toBeUndefined();
  });

  it("keeps an explicit null body value (clearing a score)", async () => {
    const r = recorder(json(200, {}));
    await apiRequest("PUT", "/api/x/scores/2026-11-09", { value: null }, r.fetch);
    expect(r.calls[0]?.init.body).toBe('{"value":null}');
  });

  it("returns undefined data for 204", async () => {
    const r = recorder(new Response(null, { status: 204 }));
    expect(await apiRequest("DELETE", "/api/session", undefined, r.fetch)).toEqual({ status: 204, data: undefined });
  });

  it("parses the error envelope into an ApiError", async () => {
    const r = recorder(
      json(422, {
        error: {
          code: "validation_error",
          message: "Invalid input",
          details: [{ field: "title", message: "Title must be at most 200 characters" }],
        },
      }),
    );
    const error = await apiRequest("POST", "/api/teams/t/issues", { title: "x" }, r.fetch).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    const apiError = error as ApiError;
    expect(apiError.status).toBe(422);
    expect(apiError.code).toBe("validation_error");
    expect(apiError.message).toBe("Invalid input");
    expect(apiError.fieldErrors).toEqual([{ field: "title", message: "Title must be at most 200 characters" }]);
    expect(errorMessage(apiError)).toBe("Invalid input Title must be at most 200 characters");
  });

  it("keeps 409 details (e.g. the active meeting id)", async () => {
    const r = recorder(json(409, { error: { code: "conflict", message: "A meeting is already active", details: { meeting_id: "mt9" } } }));
    const error = (await apiRequest("POST", "/api/teams/t/meetings", undefined, r.fetch).catch((e: unknown) => e)) as ApiError;
    expect(error.status).toBe(409);
    expect(error.details).toEqual({ meeting_id: "mt9" });
    expect(errorMessage(error)).toBe("A meeting is already active");
  });

  it("maps a non-envelope error and a network failure to ApiError", async () => {
    const r = recorder(new Response("<html>bad gateway</html>", { status: 502 }));
    const e1 = (await apiRequest("GET", "/api/me", undefined, r.fetch).catch((e: unknown) => e)) as ApiError;
    expect(e1.status).toBe(502);
    expect(e1.code).toBe("http_error");

    const failing: FetchLike = async () => {
      throw new TypeError("Failed to fetch");
    };
    const e2 = (await apiRequest("GET", "/api/me", undefined, failing).catch((e: unknown) => e)) as ApiError;
    expect(e2.status).toBe(0);
    expect(e2.code).toBe("network_error");
  });

  it("refuses non-API paths", async () => {
    const r = recorder(json(200, {}));
    await expect(apiRequest("GET", "https://evil.example/api/me", undefined, r.fetch)).rejects.toThrow();
    expect(r.calls).toHaveLength(0);
  });
});

describe("apiPath", () => {
  it("URL-encodes each id segment", () => {
    expect(apiPath`/api/teams/${"team lead"}/issues/${"a/b"}`).toBe("/api/teams/team%20lead/issues/a%2Fb");
  });

  it("refuses empty, '.' and '..' segments, which the URL parser would collapse or climb", () => {
    for (const bad of ["", ".", ".."]) {
      expect(() => apiPath`/api/teams/${bad}/scorecard`, JSON.stringify(bad)).toThrow(RangeError);
      expect(() => apiPath`/api/teams/team_lead/issues/${bad}`, JSON.stringify(bad)).toThrow(RangeError);
    }
  });

  it("still encodes look-alike segments that are not exactly '.' or '..'", () => {
    expect(apiPath`/api/teams/${"..."}/issues/${"../me"}`).toBe("/api/teams/.../issues/..%2Fme");
    expect(apiPath`/api/teams/${"%2e%2e"}`).toBe("/api/teams/%252e%252e");
  });
});

describe("staleCurrent (BONUS-2, INT-21)", () => {
  const cell = { measurable_id: "m1", week_start: "2026-11-02", value: 12, status: "on_track" };

  it("FE-40 returns the server's current value from a stale-write 409", async () => {
    const r = recorder(
      json(409, { error: { code: "conflict", message: "Someone else changed this score", details: { current: cell } } }),
    );
    const error = await apiRequest("PUT", "/api/teams/t/measurables/m1/scores/2026-11-02", { value: 1 }, r.fetch).catch(
      (e: unknown) => e,
    );
    expect(staleCurrent(error)).toEqual(cell);
    expect(errorMessage(error)).toBe("Someone else changed this score");
  });

  it("FE-41 is null for any other error, including INT-20's solved-Issue 409", () => {
    expect(staleCurrent(new ApiError(409, "conflict", "This Issue is solved; its priority can no longer change"))).toBeNull();
    expect(staleCurrent(new ApiError(409, "conflict", "x", { meeting_id: "mt1" }))).toBeNull();
    expect(staleCurrent(new ApiError(422, "validation_error", "x", { current: cell }))).toBeNull();
    expect(staleCurrent(new ApiError(409, "conflict", "x", { current: null }))).toBeNull();
    expect(staleCurrent(new Error("boom"))).toBeNull();
  });
});
