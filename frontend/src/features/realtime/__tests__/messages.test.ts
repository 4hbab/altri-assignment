/** parseServerMessage (src/features/realtime/messages.ts): only known frame shapes are trusted. */
import { describe, expect, it } from "vitest";

import { parseServerMessage } from "../messages";
import { T, meetingState } from "./fixtures";

const raw = (value: unknown) => JSON.stringify(value);

describe("parseServerMessage", () => {
  it("parses hello with a meeting and with null", () => {
    const meeting = meetingState({ id: "mt1", server_now: T(0) });
    expect(parseServerMessage(raw({ type: "hello", server_now: T(0), meeting }))).toEqual({
      type: "hello",
      server_now: T(0),
      meeting,
    });
    expect(parseServerMessage(raw({ type: "hello", server_now: T(0), meeting: null }))).toEqual({
      type: "hello",
      server_now: T(0),
      meeting: null,
    });
  });

  it("refuses non-JSON, non-objects, a missing type and unknown types", () => {
    for (const text of ["", "not json", "42", "null", '"hello"', "[]", raw({}), raw({ type: 7 }), raw({ type: "nope" })]) {
      expect(parseServerMessage(text), text).toBeNull();
    }
  });

  it("refuses a hello without server_now or with a malformed meeting", () => {
    expect(parseServerMessage(raw({ type: "hello", meeting: null }))).toBeNull();
    expect(parseServerMessage(raw({ type: "hello", server_now: T(0), meeting: { id: "mt1" } }))).toBeNull();
    expect(parseServerMessage(raw({ type: "hello", server_now: T(0) }))).toBeNull(); // meeting missing, not null
  });

  it("refuses a meeting frame whose meeting is malformed", () => {
    expect(parseServerMessage(raw({ type: "meeting" }))).toBeNull();
    expect(parseServerMessage(raw({ type: "meeting", meeting: null }))).toBeNull();
    expect(parseServerMessage(raw({ type: "meeting", meeting: { id: 1, section: "ids", server_now: T(0) } }))).toBeNull();
    expect(parseServerMessage(raw({ type: "meeting", meeting: { id: "mt1", server_now: T(0) } }))).toBeNull();
    const meeting = meetingState({ id: "mt1", server_now: T(0) });
    expect(parseServerMessage(raw({ type: "meeting", meeting }))).toEqual({ type: "meeting", meeting });
  });

  it("filters unknown resources out of an invalidate", () => {
    expect(
      parseServerMessage(raw({ type: "invalidate", resources: ["issues", "users", 3, null, "rocks", "__proto__"] })),
    ).toEqual({ type: "invalidate", resources: ["issues", "rocks"] });
    expect(parseServerMessage(raw({ type: "invalidate", resources: "issues" }))).toBeNull();
  });

  it("parses time_sync, pong and error", () => {
    expect(parseServerMessage(raw({ type: "time_sync", server_now: T(5) }))).toEqual({ type: "time_sync", server_now: T(5) });
    expect(parseServerMessage(raw({ type: "time_sync" }))).toBeNull();
    expect(parseServerMessage(raw({ type: "pong", extra: 1 }))).toEqual({ type: "pong" });
    expect(parseServerMessage(raw({ type: "error", code: "unsupported" }))).toEqual({ type: "error", code: "unsupported" });
    expect(parseServerMessage(raw({ type: "error" }))).toEqual({ type: "error", code: "unknown" });
  });
});
