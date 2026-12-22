import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../lib/api/client.ts";
import {
  createIncident,
  getIncident,
  getSuggestedTickets,
  linkTickets,
  listIncidents,
  listLinkedTickets,
  unlinkTicket,
  updateIncident,
} from "../../services/incidentService.ts";
import { listAllMembers } from "../../services/memberService.ts";
import { fakeRealtime } from "../../test/fakeRealtime.ts";
import { makeIncident, makeIncidentSummary } from "../../test/incidentFixtures.ts";
import { renderIncidentRoutes } from "../../test/renderIncidentRoutes.tsx";
import { makeTicket, ME_ID, MEMBERS, ORG_ID, pageOf, SAM_ID } from "../../test/ticketFixtures.ts";

vi.mock("../../services/incidentService.ts", () => ({
  listIncidents: vi.fn(),
  getIncident: vi.fn(),
  createIncident: vi.fn(),
  updateIncident: vi.fn(),
  listLinkedTickets: vi.fn(),
  linkTickets: vi.fn(),
  unlinkTicket: vi.fn(),
  getSuggestedTickets: vi.fn(),
}));
vi.mock("../../services/memberService.ts", () => ({ listAllMembers: vi.fn() }));

beforeEach(() => {
  vi.mocked(listIncidents).mockResolvedValue(pageOf([makeIncidentSummary()]));
  vi.mocked(getIncident).mockResolvedValue(makeIncident());
  vi.mocked(listLinkedTickets).mockResolvedValue(pageOf([makeTicket()]));
  vi.mocked(getSuggestedTickets).mockResolvedValue([]);
  vi.mocked(listAllMembers).mockResolvedValue(MEMBERS);
});

function location() {
  return screen.getByTestId("location").textContent;
}

describe("IncidentListPage", () => {
  it("lists open incidents by default", async () => {
    renderIncidentRoutes("/incidents");

    const link = await screen.findByRole("link", { name: "VPN outage" });
    expect(link).toHaveAttribute("href", "/incidents/3");
    const row = within(link.closest("tr") as HTMLElement);
    expect(row.getByText("INC-3")).toBeInTheDocument();
    expect(row.getByText("SEV2 · major")).toBeInTheDocument();
    expect(row.getByText("Investigating")).toBeInTheDocument();
    expect(row.getByText("sam.agent")).toBeInTheDocument();
    expect(listIncidents).toHaveBeenCalledWith(
      ORG_ID,
      { page: 1, pageSize: 20, status: ["INVESTIGATING", "IDENTIFIED", "MONITORING"] },
      expect.any(AbortSignal),
    );
  });

  it("switches the view in the URL", async () => {
    renderIncidentRoutes("/incidents");
    await screen.findByRole("link", { name: "VPN outage" });

    await userEvent.selectOptions(screen.getByLabelText("Show"), "all");

    expect(location()).toBe("/incidents?view=all");
    await waitFor(() => {
      expect(listIncidents).toHaveBeenLastCalledWith(
        ORG_ID,
        { page: 1, pageSize: 20, status: [] },
        expect.any(AbortSignal),
      );
    });
  });

  it("shows an empty state and reloads on incident events", async () => {
    vi.mocked(listIncidents).mockResolvedValue(pageOf([]));
    const realtime = fakeRealtime();
    renderIncidentRoutes("/incidents", "SUPPORT_AGENT", realtime.value);

    expect(await screen.findByText("No open incidents.")).toBeInTheDocument();
    act(() => {
      realtime.emit({ type: "incident.changed", incidentNumber: 9 });
    });
    await waitFor(() => {
      expect(listIncidents).toHaveBeenCalledTimes(2);
    });
  });
});

describe("IncidentCreatePage", () => {
  it("validates and creates an incident owned by the caller", async () => {
    vi.mocked(createIncident).mockResolvedValue(makeIncident({ number: 4 }));
    renderIncidentRoutes("/incidents/new");
    await waitFor(() => {
      expect(screen.getByLabelText("Owner")).toBeEnabled();
    });

    await userEvent.click(screen.getByRole("button", { name: "Create incident" }));
    expect(screen.getByText("Enter a title.")).toBeInTheDocument();
    expect(createIncident).not.toHaveBeenCalled();

    // Only staff may own an incident.
    const owner = within(screen.getByLabelText("Owner"));
    expect(owner.queryByRole("option", { name: "emma.employee" })).not.toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("Title"), "  VPN outage ");
    await userEvent.type(screen.getByLabelText("Description"), "Gateway down.");
    await userEvent.type(screen.getByLabelText("Affected service (optional)"), "VPN");
    await userEvent.selectOptions(screen.getByLabelText("Severity"), "SEV1");
    await userEvent.click(screen.getByRole("button", { name: "Create incident" }));

    expect(createIncident).toHaveBeenCalledWith(ORG_ID, {
      title: "VPN outage",
      description: "Gateway down.",
      affectedService: "VPN",
      severity: "SEV1",
      ownerId: ME_ID,
    });
    await waitFor(() => {
      expect(location()).toBe("/incidents/4");
    });
  });
});

describe("IncidentDetailPage", () => {
  it("shows the incident and its linked tickets", async () => {
    renderIncidentRoutes("/incidents/3");

    expect(await screen.findByRole("heading", { name: /INC-3 VPN outage/ })).toBeInTheDocument();
    expect(screen.getByText("VPN gateway rejects logins.")).toBeInTheDocument();
    const linked = await screen.findByRole("link", { name: "#42 VPN drops every hour" });
    expect(linked).toHaveAttribute("href", "/tickets/42");
  });

  it("shows not found for another organization's incident", async () => {
    vi.mocked(getIncident).mockRejectedValue(new ApiError(404, "INCIDENT_NOT_FOUND", "No."));
    renderIncidentRoutes("/incidents/3");
    expect(await screen.findByText("Incident not found")).toBeInTheDocument();
  });

  it("saves only the changed fields", async () => {
    vi.mocked(updateIncident).mockResolvedValue({
      ...makeIncident({ severity: "SEV1", owner: null }),
      resolvedTicketNumbers: [],
    });
    renderIncidentRoutes("/incidents/3");
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));

    const form = within(screen.getByRole("form", { name: "Edit incident" }));
    await userEvent.selectOptions(form.getByLabelText("Severity"), "SEV1");
    await userEvent.selectOptions(form.getByLabelText("Owner"), "");
    await userEvent.click(form.getByRole("button", { name: "Save" }));

    expect(updateIncident).toHaveBeenCalledWith(ORG_ID, 3, { severity: "SEV1", ownerId: null });
    expect(await screen.findByText("SEV1 · critical")).toBeInTheDocument();
    expect(screen.getByText("No owner")).toBeInTheDocument();
  });

  it("resolves the incident and its open tickets after confirmation", async () => {
    vi.mocked(updateIncident).mockResolvedValue({
      ...makeIncident({ status: "RESOLVED", resolvedAt: "2026-12-22T10:00:00Z" }),
      resolvedTicketNumbers: [42],
    });
    renderIncidentRoutes("/incidents/3");
    await screen.findByRole("heading", { name: /INC-3/ });

    await userEvent.selectOptions(screen.getByLabelText("Move to"), "RESOLVED");
    await userEvent.click(screen.getByRole("button", { name: "Change status" }));
    const dialog = within(screen.getByRole("alertdialog", { name: "Confirm resolving" }));
    await userEvent.click(dialog.getByLabelText("Also resolve 1 open linked ticket"));
    await userEvent.click(dialog.getByRole("button", { name: "Resolve incident" }));

    expect(updateIncident).toHaveBeenCalledWith(ORG_ID, 3, {
      status: "RESOLVED",
      resolveLinkedTickets: true,
    });
    expect(await screen.findByText("Resolved ticket #42.")).toBeInTheDocument();
    // Resolved incidents take no new tickets.
    expect(screen.queryByRole("button", { name: "Link tickets" })).not.toBeInTheDocument();
  });

  it("moves to other statuses without confirmation or ticket changes", async () => {
    vi.mocked(updateIncident).mockResolvedValue({
      ...makeIncident({ status: "IDENTIFIED" }),
      resolvedTicketNumbers: [],
    });
    renderIncidentRoutes("/incidents/3");
    await screen.findByRole("heading", { name: /INC-3/ });

    await userEvent.selectOptions(screen.getByLabelText("Move to"), "IDENTIFIED");
    await userEvent.click(screen.getByRole("button", { name: "Change status" }));

    expect(updateIncident).toHaveBeenCalledWith(ORG_ID, 3, { status: "IDENTIFIED" });
  });

  it("links tickets by number and shows conflicts", async () => {
    vi.mocked(linkTickets)
      .mockRejectedValueOnce(
        new ApiError(409, "TICKET_IN_OTHER_INCIDENT", "Ticket #43 is part of INC-1."),
      )
      .mockResolvedValue(makeIncident({ linkedTicketCount: 2 }));
    renderIncidentRoutes("/incidents/3");
    const input = await screen.findByLabelText("Ticket numbers");

    await userEvent.type(input, "abc");
    await userEvent.click(screen.getByRole("button", { name: "Link tickets" }));
    expect(screen.getByText(/Enter ticket numbers/)).toBeInTheDocument();
    expect(linkTickets).not.toHaveBeenCalled();

    await userEvent.clear(input);
    await userEvent.type(input, "43, #44");
    await userEvent.click(screen.getByRole("button", { name: "Link tickets" }));
    expect(await screen.findByText("Ticket #43 is part of INC-1.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Link tickets" }));
    expect(linkTickets).toHaveBeenLastCalledWith(ORG_ID, 3, [43, 44]);
    expect(await screen.findByRole("heading", { name: "Linked tickets (2)" })).toBeInTheDocument();
  });

  it("links selected suggestions", async () => {
    vi.mocked(getSuggestedTickets).mockResolvedValue([
      makeTicket({ id: "t50", number: 50, title: "VPN fails" }),
      makeTicket({ id: "t51", number: 51, title: "VPN slow" }),
    ]);
    vi.mocked(linkTickets).mockResolvedValue(makeIncident({ linkedTicketCount: 2 }));
    renderIncidentRoutes("/incidents/3");

    await userEvent.click(await screen.findByLabelText(/#51 VPN slow/));
    await userEvent.click(screen.getByRole("button", { name: "Link selected (1)" }));

    expect(linkTickets).toHaveBeenCalledWith(ORG_ID, 3, [51]);
  });

  it("unlinks a ticket and reloads the incident", async () => {
    vi.mocked(unlinkTicket).mockResolvedValue();
    renderIncidentRoutes("/incidents/3");

    await userEvent.click(await screen.findByRole("button", { name: "Unlink ticket #42" }));

    expect(unlinkTicket).toHaveBeenCalledWith(ORG_ID, 3, 42);
    await waitFor(() => {
      expect(getIncident).toHaveBeenCalledTimes(2);
    });
  });

  it("reloads on events for this incident only", async () => {
    const realtime = fakeRealtime();
    renderIncidentRoutes("/incidents/3", "SUPPORT_AGENT", realtime.value);
    await screen.findByRole("heading", { name: /INC-3/ });

    act(() => {
      realtime.emit({ type: "incident.changed", incidentNumber: 4 });
    });
    act(() => {
      realtime.emit({ type: "incident.changed", incidentNumber: 3 });
    });

    await waitFor(() => {
      expect(getIncident).toHaveBeenCalledTimes(2);
    });
  });

  it("asks for a service before suggesting tickets", async () => {
    vi.mocked(getIncident).mockResolvedValue(makeIncident({ affectedService: null }));
    renderIncidentRoutes("/incidents/3");
    expect(await screen.findByText(/Set an affected service/)).toBeInTheDocument();
  });

  it("keeps the owner select to staff", async () => {
    renderIncidentRoutes("/incidents/3");
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const owner = within(screen.getByLabelText("Owner"));
    expect(owner.getByRole("option", { name: "sam.agent" })).toHaveAttribute("value", SAM_ID);
    expect(owner.queryByRole("option", { name: "emma.employee" })).not.toBeInTheDocument();
  });
});
