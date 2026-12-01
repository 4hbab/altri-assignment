/**
 * Same-origin JSON client for `/api/*` (docs/contracts.md sections 1 and 5).
 *
 * - Requests go to the page's own origin (the reverse proxy routes `/api` to FastAPI) with the
 *   session cookie. Same-origin requests need no CSRF header: the browser's own `Origin` and
 *   `Sec-Fetch-Site` pass the server's check (INT-14).
 * - A write with a body always sends `Content-Type: application/json`; a bodiless write sends no
 *   body and no content type (anything else is a 415).
 * - Every non-2xx response is turned into an `ApiError` carrying the error envelope's code,
 *   message and details, so the UI can show the server's own message.
 */
import type { ErrorEnvelope, FieldError } from "./types";

export type HttpMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }

  /** Per-field messages of a 422 (`details` is a list of `{field, message}`). */
  get fieldErrors(): FieldError[] {
    if (!Array.isArray(this.details)) return [];
    return this.details.filter(
      (d): d is FieldError =>
        typeof d === "object" && d !== null && typeof (d as FieldError).message === "string",
    );
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

export function isNotFound(error: unknown): boolean {
  return isApiError(error) && error.status === 404;
}

export function isUnauthenticated(error: unknown): boolean {
  return isApiError(error) && error.status === 401;
}

/**
 * The server's current value from a stale-write 409 (BONUS-2, INT-21): `details.current` (a Cell
 * for a score, an Issue for a priority). Null for every other error, including INT-20's 409 for a
 * solved Issue, whose details are null.
 */
export function staleCurrent<T>(error: unknown): T | null {
  if (!isApiError(error) || error.status !== 409 || typeof error.details !== "object" || error.details === null) {
    return null;
  }
  const current = (error.details as { current?: unknown }).current;
  return typeof current === "object" && current !== null ? (current as T) : null;
}

/** The text to show for a failed action: the server's message, plus any distinct field messages. */
export function errorMessage(error: unknown): string {
  if (isApiError(error)) {
    const extra = error.fieldErrors.map((f) => f.message).filter((m) => m && m !== error.message);
    return [error.message, ...extra].join(" ");
  }
  return "Something went wrong. Please try again.";
}

function isEnvelope(body: unknown): body is ErrorEnvelope {
  if (typeof body !== "object" || body === null) return false;
  const error = (body as { error?: unknown }).error;
  return (
    typeof error === "object" &&
    error !== null &&
    typeof (error as { code?: unknown }).code === "string" &&
    typeof (error as { message?: unknown }).message === "string"
  );
}

export interface ApiResponse<T> {
  status: number;
  data: T;
}

export type FetchLike = (input: string, init: RequestInit) => Promise<Response>;

/**
 * Perform one request. `body === undefined` means a bodiless request (no Content-Type header).
 * `fetchImpl` exists for unit tests; the app always uses the global fetch.
 */
export async function apiRequest<T>(
  method: HttpMethod,
  path: string,
  body?: unknown,
  fetchImpl: FetchLike = (input, init) => fetch(input, init),
): Promise<ApiResponse<T>> {
  if (!path.startsWith("/api/")) throw new Error(`API paths must start with /api/: ${path}`);
  const init: RequestInit = { method, credentials: "same-origin", cache: "no-store" };
  if (body !== undefined) {
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetchImpl(path, init);
  } catch {
    throw new ApiError(0, "network_error", "Can't reach the server. Check your connection and try again.");
  }

  if (response.status === 204) return { status: 204, data: undefined as T };

  let parsed: unknown = null;
  const text = await response.text();
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }

  if (!response.ok) {
    if (isEnvelope(parsed)) {
      throw new ApiError(response.status, parsed.error.code, parsed.error.message, parsed.error.details ?? null);
    }
    throw new ApiError(response.status, "http_error", `Request failed (HTTP ${response.status}).`);
  }
  return { status: response.status, data: parsed as T };
}

/** Segments that would change the path's structure once the URL is normalised. */
const UNSAFE_SEGMENTS = new Set(["", ".", ".."]);

/**
 * Build an `/api/...` path from literal parts and id segments. Each segment is URL-encoded, and
 * an empty, "." or ".." segment is refused: encoding leaves those unchanged, and the URL parser
 * would collapse or climb them (`/api/teams/../me`), reaching a different route.
 */
export function apiPath(strings: TemplateStringsArray, ...segments: string[]): string {
  for (const segment of segments) {
    if (UNSAFE_SEGMENTS.has(segment)) throw new RangeError(`Invalid API path segment: ${JSON.stringify(segment)}`);
  }
  return strings.reduce(
    (out, part, i) => out + part + (i < segments.length ? encodeURIComponent(segments[i] ?? "") : ""),
    "",
  );
}
