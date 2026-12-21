import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiRequest, setAccessTokenProvider } from "./client.ts";

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

function stubFetch(implementation: (...args: Parameters<typeof fetch>) => Promise<Response>) {
  const fetchMock = vi.fn(implementation);
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

async function catchError(promise: Promise<unknown>): Promise<unknown> {
  try {
    await promise;
  } catch (error) {
    return error;
  }
  throw new Error("expected the promise to reject");
}

describe("apiRequest", () => {
  it("prefixes the path and returns parsed JSON", async () => {
    const fetchMock = stubFetch(() => Promise.resolve(jsonResponse({ id: 1 })));

    await expect(apiRequest("/things/1")).resolves.toEqual({ id: 1 });

    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/v1/things/1");
    expect(init?.method).toBe("GET");
    expect(init?.body).toBeUndefined();
  });

  it("sends a JSON body with a content type", async () => {
    const fetchMock = stubFetch(() => Promise.resolve(jsonResponse({ ok: true }, 201)));

    await apiRequest("/things", { method: "POST", body: { title: "Printer" } });

    const init = fetchMock.mock.calls[0]?.[1];
    expect(init?.body).toBe('{"title":"Printer"}');
    expect(init?.headers).toMatchObject({ "Content-Type": "application/json" });
  });

  it("sends form data as is and leaves the content type to the browser", async () => {
    const fetchMock = stubFetch(() => Promise.resolve(jsonResponse({ ok: true }, 201)));
    const form = new FormData();
    form.append("title", "Printer");

    await apiRequest("/things", { method: "POST", body: form });

    const init = fetchMock.mock.calls[0]?.[1];
    expect(init?.body).toBe(form);
    expect(init?.headers).not.toHaveProperty("Content-Type");
  });

  it("returns undefined for an empty 204 response", async () => {
    stubFetch(() => Promise.resolve(new Response(null, { status: 204 })));

    await expect(apiRequest("/things/1", { method: "DELETE" })).resolves.toBeUndefined();
  });

  it("turns a backend error body into an ApiError", async () => {
    stubFetch(() =>
      Promise.resolve(
        jsonResponse(
          {
            error: { code: "VALIDATION_ERROR", message: "The request is invalid.", details: { x: 1 } },
            requestId: "req-1",
          },
          422,
        ),
      ),
    );

    const error = await catchError(apiRequest("/things"));

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 422,
      code: "VALIDATION_ERROR",
      message: "The request is invalid.",
      requestId: "req-1",
      details: { x: 1 },
    });
  });

  it("uses a friendly message for gateway errors without a JSON body", async () => {
    stubFetch(() =>
      Promise.resolve(
        new Response("<html>Bad Gateway</html>", {
          status: 502,
          headers: { "X-Request-Id": "req-2" },
        }),
      ),
    );

    const error = await catchError(apiRequest("/things"));

    expect(error).toMatchObject({
      status: 502,
      code: "SERVICE_UNAVAILABLE",
      requestId: "req-2",
    });
    expect((error as ApiError).message).not.toContain("html");
  });

  it("returns the body for accepted error statuses", async () => {
    stubFetch(() => Promise.resolve(jsonResponse({ status: "error" }, 503)));

    await expect(apiRequest("/health", { acceptStatuses: [503] })).resolves.toEqual({
      status: "error",
    });
  });

  it("reports a network failure", async () => {
    stubFetch(() => Promise.reject(new TypeError("Failed to fetch")));

    const error = await catchError(apiRequest("/things"));

    expect(error).toMatchObject({ status: 0, code: "NETWORK_ERROR" });
  });

  it("reports a timeout", async () => {
    stubFetch(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            reject(new DOMException("aborted", "AbortError"));
          });
        }),
    );

    const error = await catchError(apiRequest("/things", { timeoutMs: 10 }));

    expect(error).toMatchObject({ code: "TIMEOUT" });
  });

  it("rethrows the abort when the caller cancels", async () => {
    stubFetch(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            reject(new DOMException("aborted", "AbortError"));
          });
        }),
    );
    const controller = new AbortController();

    const pending = catchError(apiRequest("/things", { signal: controller.signal }));
    controller.abort();
    const error = await pending;

    expect(error).not.toBeInstanceOf(ApiError);
    expect((error as DOMException).name).toBe("AbortError");
  });
});

describe("apiRequest auth headers", () => {
  afterEach(() => {
    setAccessTokenProvider(null);
  });

  function headersOf(fetchMock: ReturnType<typeof stubFetch>): Record<string, string> {
    const init = fetchMock.mock.calls[0]?.[1];
    return (init?.headers ?? {}) as Record<string, string>;
  }

  it("sends no Authorization header without a token provider", async () => {
    const fetchMock = stubFetch(() => Promise.resolve(jsonResponse({})));
    await apiRequest("/health");
    expect(headersOf(fetchMock).Authorization).toBeUndefined();
  });

  it("sends the current access token as a Bearer header", async () => {
    let token: string | null = "token-1";
    setAccessTokenProvider(() => token);
    const fetchMock = stubFetch(() => Promise.resolve(jsonResponse({})));

    await apiRequest("/me");
    token = null;
    await apiRequest("/me");

    expect((fetchMock.mock.calls[0]?.[1]?.headers as Record<string, string>).Authorization).toBe(
      "Bearer token-1",
    );
    expect(
      (fetchMock.mock.calls[1]?.[1]?.headers as Record<string, string>).Authorization,
    ).toBeUndefined();
  });

  it("sends X-Organization-Id only when an organization is given", async () => {
    const fetchMock = stubFetch(() => Promise.resolve(jsonResponse({})));

    await apiRequest("/organization", { organizationId: "org-1" });
    await apiRequest("/me");

    expect((fetchMock.mock.calls[0]?.[1]?.headers as Record<string, string>)["X-Organization-Id"]).toBe(
      "org-1",
    );
    expect(
      (fetchMock.mock.calls[1]?.[1]?.headers as Record<string, string>)["X-Organization-Id"],
    ).toBeUndefined();
  });
});
