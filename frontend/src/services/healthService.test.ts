import { describe, expect, it, vi } from "vitest";

import { getHealth } from "./healthService.ts";

function stubResponse(body: unknown, status: number) {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(new Response(JSON.stringify(body), { status }))),
  );
}

describe("getHealth", () => {
  it("returns a healthy response", async () => {
    stubResponse({ status: "ok", checks: { database: "ok", redis: "ok" } }, 200);

    await expect(getHealth()).resolves.toEqual({
      status: "ok",
      checks: { database: "ok", redis: "ok" },
    });
  });

  it("treats 503 as a valid degraded answer", async () => {
    stubResponse({ status: "error", checks: { database: "ok", redis: "unavailable" } }, 503);

    await expect(getHealth()).resolves.toEqual({
      status: "error",
      checks: { database: "ok", redis: "unavailable" },
    });
  });

  it("rejects an unexpected response shape", async () => {
    stubResponse({ status: "maybe" }, 200);

    await expect(getHealth()).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });
});
