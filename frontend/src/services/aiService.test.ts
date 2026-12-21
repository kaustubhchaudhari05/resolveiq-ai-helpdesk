import { afterEach, describe, expect, it, vi } from "vitest";

import { ORGANIZATION_HEADER } from "../lib/api/client.ts";
import { ANALYSIS_ID, makeAnalysis, makeTicket, ORG_ID } from "../test/ticketFixtures.ts";
import { makeCitation } from "../test/knowledgeFixtures.ts";
import {
  applySuggestions,
  getRecommendations,
  getTicketAnalysis,
  requestTicketAnalysis,
} from "./aiService.ts";

function stubFetch(body: unknown, status = 200) {
  const fetchMock = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(() =>
    Promise.resolve(new Response(JSON.stringify(body), { status })),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function lastCall(fetchMock: ReturnType<typeof stubFetch>) {
  const call = fetchMock.mock.calls.at(-1);
  if (!call) throw new Error("fetch was not called");
  const [url, init] = call;
  return { url, init, headers: init.headers as Record<string, string> };
}

function errorBody(code: string) {
  return { error: { code, message: "Nope." }, requestId: "r1" };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ai service", () => {
  it("loads the newest analysis with the organization header", async () => {
    const fetchMock = stubFetch(makeAnalysis());

    const analysis = await getTicketAnalysis(ORG_ID, 42);

    expect(analysis?.priority).toBe("HIGH");
    const { url, headers } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/tickets/42/ai-analysis");
    expect(headers[ORGANIZATION_HEADER]).toBe(ORG_ID);
  });

  it("returns null when the ticket has no analysis", async () => {
    stubFetch(errorBody("AI_ANALYSIS_NOT_FOUND"), 404);

    await expect(getTicketAnalysis(ORG_ID, 42)).resolves.toBeNull();
  });

  it("still fails when the ticket itself is missing", async () => {
    stubFetch(errorBody("TICKET_NOT_FOUND"), 404);

    await expect(getTicketAnalysis(ORG_ID, 42)).rejects.toMatchObject({
      status: 404,
      code: "TICKET_NOT_FOUND",
    });
  });

  it.each([
    { status: "DONE" },
    { priority: "URGENT" },
    { ticketChanged: "no" },
    { requestedBy: "sam" },
  ])("rejects an unexpected analysis %j", async (change) => {
    stubFetch({ ...makeAnalysis(), ...change });

    await expect(getTicketAnalysis(ORG_ID, 42)).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
    });
  });

  it("requests a new analysis", async () => {
    const fetchMock = stubFetch(makeAnalysis({ status: "PENDING", summary: null }), 202);

    const analysis = await requestTicketAnalysis(ORG_ID, 42);

    expect(analysis.status).toBe("PENDING");
    const { url, init } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/tickets/42/ai-analysis");
    expect(init.method).toBe("POST");
  });

  it("applies the chosen fields and returns the ticket", async () => {
    const fetchMock = stubFetch(makeTicket({ priority: "HIGH" }));

    const ticket = await applySuggestions(ORG_ID, 42, ANALYSIS_ID, ["priority"]);

    expect(ticket.priority).toBe("HIGH");
    const { url, init } = lastCall(fetchMock);
    expect(url).toBe(`/api/v1/tickets/42/ai-analysis/${ANALYSIS_ID}/apply`);
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ fields: ["priority"] });
  });

  it("asks for resolution steps", async () => {
    const fetchMock = stubFetch({
      status: "ANSWERED",
      steps: [{ text: "Reset the token [1]", citations: [1] }],
      citations: [makeCitation()],
      aiGenerated: true,
      provider: "ollama",
      model: "qwen",
    });

    const result = await getRecommendations(ORG_ID, 42);

    expect(result.steps[0]?.citations).toEqual([1]);
    const { url, init, headers } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/tickets/42/recommendations");
    expect(init.method).toBe("POST");
    expect(headers[ORGANIZATION_HEADER]).toBe(ORG_ID);
  });

  it("rejects malformed steps", async () => {
    stubFetch({
      status: "ANSWERED",
      steps: [{ text: "Reset", citations: ["1"] }],
      citations: [],
      aiGenerated: true,
      provider: null,
      model: null,
    });

    await expect(getRecommendations(ORG_ID, 42)).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
    });
  });
});
