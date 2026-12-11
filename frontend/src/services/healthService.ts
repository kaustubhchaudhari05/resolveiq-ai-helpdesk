import { ApiError, apiRequest } from "../lib/api/client.ts";
import type { HealthResponse } from "../types/health.ts";

function isHealthResponse(value: unknown): value is HealthResponse {
  if (typeof value !== "object" || value === null) return false;
  if (!("status" in value) || (value.status !== "ok" && value.status !== "error")) return false;
  if (!("checks" in value) || typeof value.checks !== "object" || value.checks === null) {
    return false;
  }
  return Object.values(value.checks).every((check) => check === "ok" || check === "unavailable");
}

/** GET /health. A 503 is a valid answer (a dependency is down), not an error. */
export async function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const options = signal ? { signal, acceptStatuses: [503] } : { acceptStatuses: [503] };
  const data = await apiRequest<unknown>("/health", options);
  if (!isHealthResponse(data)) {
    throw new ApiError(502, "INVALID_RESPONSE", "The server sent an unexpected response.");
  }
  return data;
}
