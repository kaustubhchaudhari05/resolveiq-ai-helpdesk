/** Mirrors the backend's GET /api/v1/health response. */
export type CheckStatus = "ok" | "unavailable";

export interface HealthResponse {
  status: "ok" | "error";
  checks: Record<string, CheckStatus>;
}
