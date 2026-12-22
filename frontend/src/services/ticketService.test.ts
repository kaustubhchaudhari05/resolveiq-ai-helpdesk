import { describe, expect, it, vi } from "vitest";

import { ORGANIZATION_HEADER } from "../lib/api/client.ts";
import { makeComment, makeEvent, makeTicket, ORG_ID, pageOf } from "../test/ticketFixtures.ts";
import type { Ticket } from "../types/ticket.ts";
import {
  addComment,
  createTicket,
  getTicket,
  getTicketHistory,
  listComments,
  listTickets,
  ticketListParams,
  updateTicket,
} from "./ticketService.ts";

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

describe("ticketListParams", () => {
  it("repeats list filters and keeps the other parameters", () => {
    const params = ticketListParams({
      page: 2,
      pageSize: 20,
      status: ["OPEN", "IN_PROGRESS"],
      priority: ["HIGH"],
      assignee: "none",
      requester: "me",
      sla: "breached",
      sort: "-priority",
    });
    expect(params.getAll("status")).toEqual(["OPEN", "IN_PROGRESS"]);
    expect(params.toString()).toBe(
      "page=2&pageSize=20&status=OPEN&status=IN_PROGRESS&priority=HIGH" +
        "&assignee=none&requester=me&sla=breached&sort=-priority",
    );
  });

  it("is empty without a query", () => {
    expect(ticketListParams({}).toString()).toBe("");
  });
});

describe("ticket service", () => {
  it("lists tickets with the organization header", async () => {
    const fetchMock = stubFetch(pageOf([makeTicket()]));

    const result = await listTickets(ORG_ID, { status: ["OPEN"], page: 1 });

    expect(result.items[0]?.number).toBe(42);
    const { url, headers } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/tickets?page=1&status=OPEN");
    expect(headers[ORGANIZATION_HEADER]).toBe(ORG_ID);
  });

  it("rejects a ticket with an unknown status", async () => {
    stubFetch({ ...makeTicket(), status: "ARCHIVED" });

    await expect(getTicket(ORG_ID, 42)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  it("rejects a ticket without SLA deadlines", async () => {
    stubFetch({ ...makeTicket(), sla: { resolutionDueAt: "2026-12-22T09:00:00Z" } });

    await expect(getTicket(ORG_ID, 42)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  it("rejects a detail response without available transitions", async () => {
    const withoutTransitions: Partial<Ticket> = makeTicket();
    delete withoutTransitions.availableTransitions;
    stubFetch(withoutTransitions);

    await expect(getTicket(ORG_ID, 42)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  it("creates a ticket with POST", async () => {
    const fetchMock = stubFetch(makeTicket(), 201);

    await createTicket(ORG_ID, { title: "A", description: "B" });

    const { url, init } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/tickets");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ title: "A", description: "B" });
  });

  it("sends only the given changes with PATCH, including null", async () => {
    const fetchMock = stubFetch(makeTicket());

    await updateTicket(ORG_ID, 42, { assigneeId: null, status: "OPEN" });

    const { url, init } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/tickets/42");
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body as string)).toEqual({ assigneeId: null, status: "OPEN" });
  });

  it("pages comments and posts new ones", async () => {
    const fetchMock = stubFetch(pageOf([makeComment()], { pageSize: 100 }));
    await listComments(ORG_ID, 42, 2, 100);
    expect(lastCall(fetchMock).url).toBe("/api/v1/tickets/42/comments?page=2&pageSize=100");

    stubFetch(makeComment({ isInternal: true }), 201);
    await expect(addComment(ORG_ID, 42, { body: "x", isInternal: true })).resolves.toMatchObject({
      isInternal: true,
    });
  });

  it("passes API errors through", async () => {
    stubFetch({ error: { code: "TICKET_NOT_FOUND", message: "Ticket not found." } }, 404);

    await expect(getTicket(ORG_ID, 7)).rejects.toMatchObject({
      status: 404,
      code: "TICKET_NOT_FOUND",
    });
  });

  it("accepts history entries of applied AI suggestions", async () => {
    const event = makeEvent({
      action: "ticket.ai_suggestion_applied",
      changes: { analysisId: "a1", priority: { from: "MEDIUM", to: "HIGH" } },
    });
    stubFetch(pageOf([event]));

    const result = await getTicketHistory(ORG_ID, 42, 1, 100);

    expect(result.items).toEqual([event]);
  });

  it("accepts system history entries without an actor", async () => {
    const event = makeEvent({
      action: "ticket.sla_breached",
      actor: null,
      changes: { deadline: "response", dueAt: "2026-12-22T09:00:00Z" },
    });
    stubFetch(pageOf([event]));

    const result = await getTicketHistory(ORG_ID, 42, 1, 100);

    expect(result.items).toEqual([event]);
  });

  it("rejects history entries with an unknown action", async () => {
    stubFetch(pageOf([{ ...makeEvent(), action: "ticket.deleted" }]));

    await expect(getTicketHistory(ORG_ID, 42, 1, 100)).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
    });
  });
});
