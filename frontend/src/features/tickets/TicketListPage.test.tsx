import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../lib/api/client.ts";
import { listTickets } from "../../services/ticketService.ts";
import { renderTicketRoutes } from "../../test/renderTicketRoutes.tsx";
import { EMMA, makeSla, makeTicket, ORG_ID, pageOf, SAM } from "../../test/ticketFixtures.ts";

vi.mock("../../services/ticketService.ts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/ticketService.ts")>()),
  listTickets: vi.fn(),
}));

const TICKETS = [
  makeTicket(),
  makeTicket({
    id: "t2",
    number: 41,
    title: "New starter needs access",
    status: "IN_PROGRESS",
    priority: "CRITICAL",
    category: null,
    assignee: SAM,
  }),
];

function lastQuery() {
  const call = vi.mocked(listTickets).mock.calls.at(-1);
  if (!call) throw new Error("listTickets was not called");
  expect(call[0]).toBe(ORG_ID);
  return call[1];
}

beforeEach(() => {
  vi.mocked(listTickets).mockResolvedValue(pageOf(TICKETS, { total: 2 }));
});

describe("TicketListPage", () => {
  it("shows tickets with links, badges and the requester for staff", async () => {
    renderTicketRoutes("/tickets", "SUPPORT_AGENT");

    const link = await screen.findByRole("link", { name: "VPN drops every hour" });
    expect(link).toHaveAttribute("href", "/tickets/42");
    const rows = screen.getAllByRole("row");
    expect(rows).toHaveLength(3);
    const second = within(rows[2] as HTMLElement);
    expect(second.getByText("Critical")).toBeInTheDocument();
    expect(second.getByText("In progress")).toBeInTheDocument();
    expect(second.getByText("sam.agent")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Requester" })).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText(EMMA.username ?? "")).toBeInTheDocument();
    expect(screen.getByLabelText("Assignee")).toBeInTheDocument();
    expect(screen.getByText("Page 1 of 1 (2 tickets)")).toBeInTheDocument();
    expect(lastQuery()).toEqual({ page: 1, pageSize: 20, sort: "-createdAt" });
  });

  it("shows employees their own tickets without staff-only columns and filters", async () => {
    renderTicketRoutes("/tickets", "EMPLOYEE");

    expect(await screen.findByRole("heading", { name: "My tickets" })).toBeInTheDocument();
    await screen.findByRole("link", { name: "VPN drops every hour" });
    expect(screen.queryByRole("columnheader", { name: "Requester" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Assignee")).not.toBeInTheDocument();
  });

  it("reads filters from the URL", async () => {
    renderTicketRoutes("/tickets?status=RESOLVED&assignee=me&sort=-priority&page=2");

    await screen.findByRole("link", { name: "VPN drops every hour" });
    expect(lastQuery()).toEqual({
      page: 2,
      pageSize: 20,
      sort: "-priority",
      status: ["RESOLVED"],
      assignee: "me",
    });
    expect(screen.getByLabelText("Status")).toHaveValue("RESOLVED");
  });

  it("marks overdue tickets and filters by SLA state", async () => {
    vi.mocked(listTickets).mockResolvedValue(
      pageOf([makeTicket({ sla: makeSla({ resolutionBreached: true }) })]),
    );
    const user = userEvent.setup();
    renderTicketRoutes("/tickets", "SUPPORT_AGENT");
    await screen.findByRole("link", { name: "VPN drops every hour" });
    expect(screen.getByRole("columnheader", { name: "SLA" })).toBeInTheDocument();
    expect(within(screen.getAllByRole("row")[1] as HTMLElement).getByText("Overdue")).toHaveClass(
      "badge--sla-overdue",
    );

    await user.selectOptions(screen.getByLabelText("SLA"), "due_soon");
    expect(screen.getByTestId("location")).toHaveTextContent("/tickets?sla=due_soon");
    expect(lastQuery()).toMatchObject({ page: 1, sla: "due_soon" });

    await user.selectOptions(screen.getByLabelText("Sort"), "resolutionDueAt");
    expect(lastQuery()).toMatchObject({ sla: "due_soon", sort: "resolutionDueAt" });
  });

  it("puts a changed filter in the URL and starts again at page 1", async () => {
    const user = userEvent.setup();
    renderTicketRoutes("/tickets?page=3");
    await screen.findByRole("link", { name: "VPN drops every hour" });

    await user.selectOptions(screen.getByLabelText("Priority"), "HIGH");

    expect(screen.getByTestId("location")).toHaveTextContent("/tickets?priority=HIGH");
    expect(lastQuery()).toMatchObject({ page: 1, priority: ["HIGH"] });
  });

  it("pages forward and back", async () => {
    vi.mocked(listTickets).mockResolvedValue(pageOf(TICKETS, { total: 45 }));
    const user = userEvent.setup();
    renderTicketRoutes("/tickets");
    expect(await screen.findByText("Page 1 of 3 (45 tickets)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "Next" }));

    expect(screen.getByTestId("location")).toHaveTextContent("/tickets?page=2");
    expect(await screen.findByText("Page 2 of 3 (45 tickets)")).toBeInTheDocument();
  });

  it("invites creating the first ticket when there are none", async () => {
    vi.mocked(listTickets).mockResolvedValue(pageOf([]));
    renderTicketRoutes("/tickets");

    expect(await screen.findByRole("link", { name: "Create the first one" })).toHaveAttribute(
      "href",
      "/tickets/new",
    );
  });

  it("offers to clear filters when nothing matches", async () => {
    vi.mocked(listTickets).mockResolvedValue(pageOf([]));
    const user = userEvent.setup();
    renderTicketRoutes("/tickets?status=CLOSED");

    expect(await screen.findByText("No tickets match these filters.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));

    expect(screen.getByTestId("location")).toHaveTextContent(/^\/tickets$/);
  });

  it("shows an error with a working retry", async () => {
    vi.mocked(listTickets)
      .mockRejectedValueOnce(new ApiError(503, "SERVICE_UNAVAILABLE", "Try again later."))
      .mockResolvedValueOnce(pageOf(TICKETS));
    const user = userEvent.setup();
    renderTicketRoutes("/tickets");

    expect(await screen.findByRole("alert")).toHaveTextContent("Try again later.");
    await user.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByRole("link", { name: "VPN drops every hour" })).toBeInTheDocument();
  });

  it("renders ticket text as text, never as HTML", async () => {
    vi.mocked(listTickets).mockResolvedValue(
      pageOf([makeTicket({ title: "<img src=x onerror=alert(1)>" })]),
    );
    renderTicketRoutes("/tickets");

    expect(await screen.findByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
  });
});
