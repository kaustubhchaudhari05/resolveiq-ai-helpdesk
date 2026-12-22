/**
 * Thin typed wrapper around fetch for the ResolveIQ API (/api/v1).
 *
 * Every failure becomes an ApiError with a user-safe message. Backend errors
 * have the shape {"error": {"code", "message", "details"?}, "requestId"}.
 */

export const API_BASE = "/api/v1";
export const DEFAULT_TIMEOUT_MS = 15_000;
export const ORGANIZATION_HEADER = "X-Organization-Id";

/** Returns the current access token, or null when signed out. Set by the auth layer. */
export type AccessTokenProvider = () => string | null;

let accessTokenProvider: AccessTokenProvider | null = null;

/** The auth layer registers how to get the token; the token itself is never stored here. */
export function setAccessTokenProvider(provider: AccessTokenProvider | null): void {
  accessTokenProvider = provider;
}

/** The current access token (null when signed out); also used by the realtime socket. */
export function getAccessToken(): string | null {
  return accessTokenProvider?.() ?? null;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly details: unknown;

  constructor(
    status: number,
    code: string,
    message: string,
    requestId: string | null = null,
    details?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
  }
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  /** Sent as JSON, or as multipart form data when a FormData. */
  body?: unknown;
  signal?: AbortSignal;
  timeoutMs?: number;
  /** Non-2xx statuses whose JSON body is returned as data instead of thrown. */
  acceptStatuses?: readonly number[];
  /** Sent as X-Organization-Id for tenant-scoped endpoints. */
  organizationId?: string;
}

interface BackendErrorBody {
  error: { code: string; message: string; details?: unknown };
  requestId?: string | null;
}

function isBackendErrorBody(value: unknown): value is BackendErrorBody {
  if (typeof value !== "object" || value === null || !("error" in value)) return false;
  const error = value.error;
  return (
    typeof error === "object" &&
    error !== null &&
    "code" in error &&
    typeof error.code === "string" &&
    "message" in error &&
    typeof error.message === "string"
  );
}

function fallbackError(status: number, requestId: string | null): ApiError {
  if (status === 502 || status === 503 || status === 504) {
    return new ApiError(
      status,
      "SERVICE_UNAVAILABLE",
      "The service is temporarily unavailable. Please try again.",
      requestId,
    );
  }
  return new ApiError(status, "HTTP_ERROR", "The request failed. Please try again.", requestId);
}

async function readJson(response: Response): Promise<unknown> {
  const text = await response.text();
  if (text === "") return undefined;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return undefined;
  }
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const {
    method = "GET",
    body,
    signal,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    acceptStatuses = [],
    organizationId,
  } = options;
  const timeoutSignal = AbortSignal.timeout(timeoutMs);
  const combinedSignal = signal ? AbortSignal.any([signal, timeoutSignal]) : timeoutSignal;

  const headers: Record<string, string> = { Accept: "application/json" };
  const accessToken = getAccessToken();
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  if (organizationId !== undefined) headers[ORGANIZATION_HEADER] = organizationId;
  const init: RequestInit = { method, headers, signal: combinedSignal, credentials: "same-origin" };
  if (body instanceof FormData) {
    // The browser sets the multipart Content-Type with its boundary.
    init.body = body;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, init);
  } catch (error) {
    if (signal?.aborted) throw error; // cancelled by the caller: not an API failure
    if (timeoutSignal.aborted) {
      throw new ApiError(0, "TIMEOUT", "The server took too long to respond. Please try again.");
    }
    throw new ApiError(
      0,
      "NETWORK_ERROR",
      "Cannot reach the server. Check your connection and try again.",
    );
  }

  const data = await readJson(response);
  const headerRequestId = response.headers.get("X-Request-Id");

  if (response.ok || acceptStatuses.includes(response.status)) {
    return data as T;
  }
  if (isBackendErrorBody(data)) {
    throw new ApiError(
      response.status,
      data.error.code,
      data.error.message,
      data.requestId ?? headerRequestId,
      data.error.details,
    );
  }
  throw fallbackError(response.status, headerRequestId);
}
