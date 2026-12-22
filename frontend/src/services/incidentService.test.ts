import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, ORGANIZATION_HEADER } from "../lib/api/client.ts";
import { makeIncident, makeIncidentSummary } from "../test/incidentFixtures.ts";
import { makeTicket, ORG_ID, pageOf } from "../test/ticketFixtures.ts";
import {
  createIncident,
  getIncident,
  getSuggestedTickets,
  linkTickets,
  listIncidents,
  listLinkedTickets,
  unlinkTicket,
  updateIncident,
} from "./incidentService.ts";

function stubFetch(body: unknown, status = 200) {
  const fetchMock = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(() =>
    Promise.resolve(
      new Response(body === undefined ? null : JSON.stringify(body), { status }),
    ),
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

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("incident service", () => {
  it("lists incidents with paging and repeated status filters", async () => {
    const fetchMock = stubFetch(pageOf([makeIncidentSummary()]));

    const page = await listIncidents(ORG_ID, {
      page: 2,
      pageSize: 20,
      status: ["INVESTIGATING", "MONITORING"],
    });

    expect(page.items[0]?.title).toBe("VPN outage");
    const { url, headers } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/incidents?page=2&pageSize=20&status=INVESTIGATING&status=MONITORING");
    expect(headers[ORGANIZATION_HEADER]).toBe(ORG_ID);
  });

  it("loads one incident and rejects a response without the description", async () => {
    stubFetch(makeIncident());
    expect((await getIncident(ORG_ID, 3)).description).toContain("VPN gateway");

    stubFetch(makeIncidentSummary());
    await expect(getIncident(ORG_ID, 3)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  it("rejects an unknown severity", async () => {
    stubFetch({ ...makeIncident(), severity: "SEV9" });
    await expect(getIncident(ORG_ID, 3)).rejects.toBeInstanceOf(ApiError);
  });

  it("creates an incident", async () => {
    const fetchMock = stubFetch(makeIncident(), 201);

    await createIncident(ORG_ID, { title: "VPN outage", description: "x", severity: "SEV2" });

    const { url, init } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/incidents");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({
      title: "VPN outage",
      description: "x",
      severity: "SEV2",
    });
  });

  it("updates an incident and returns the resolved ticket numbers", async () => {
    const fetchMock = stubFetch({
      ...makeIncident({ status: "RESOLVED", resolvedAt: "2026-12-22T10:00:00Z" }),
      resolvedTicketNumbers: [42],
    });

    const result = await updateIncident(ORG_ID, 3, {
      status: "RESOLVED",
      resolveLinkedTickets: true,
    });

    expect(result.resolvedTicketNumbers).toEqual([42]);
    const { url, init } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/incidents/3");
    expect(init.method).toBe("PATCH");
  });

  it("lists, links and unlinks tickets", async () => {
    let fetchMock = stubFetch(pageOf([makeTicket()]));
    const page = await listLinkedTickets(ORG_ID, 3, 1, 100);
    expect(page.items[0]?.number).toBe(42);
    expect(lastCall(fetchMock).url).toBe("/api/v1/incidents/3/tickets?page=1&pageSize=100");

    fetchMock = stubFetch(makeIncident({ linkedTicketCount: 2 }));
    await linkTickets(ORG_ID, 3, [42, 43]);
    expect(JSON.parse(lastCall(fetchMock).init.body as string)).toEqual({
      ticketNumbers: [42, 43],
    });

    fetchMock = stubFetch(undefined, 204);
    await unlinkTicket(ORG_ID, 3, 42);
    const { url, init } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/incidents/3/tickets/42");
    expect(init.method).toBe("DELETE");
  });

  it("loads suggested tickets", async () => {
    const fetchMock = stubFetch({ items: [makeTicket({ number: 50 })] });

    const tickets = await getSuggestedTickets(ORG_ID, 3);

    expect(tickets.map((ticket) => ticket.number)).toEqual([50]);
    expect(lastCall(fetchMock).url).toBe("/api/v1/incidents/3/suggested-tickets");
  });
});
