import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../lib/api/client.ts";
import { listAllMembers } from "../../services/memberService.ts";
import {
  addComment,
  getTicket,
  getTicketHistory,
  listComments,
  updateTicket,
} from "../../services/ticketService.ts";
import { fakeRealtime } from "../../test/fakeRealtime.ts";
import { renderTicketRoutes } from "../../test/renderTicketRoutes.tsx";
import {
  makeComment,
  makeEvent,
  makeSla,
  makeTicket,
  ME,
  ME_ID,
  MEMBERS,
  ORG_ID,
  pageOf,
  SAM,
  SAM_ID,
} from "../../test/ticketFixtures.ts";
import { parseTicketNumber } from "./TicketDetailPage.tsx";

vi.mock("../../services/ticketService.ts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/ticketService.ts")>()),
  getTicket: vi.fn(),
  updateTicket: vi.fn(),
  listComments: vi.fn(),
  addComment: vi.fn(),
  getTicketHistory: vi.fn(),
}));
vi.mock("../../services/memberService.ts", () => ({ listAllMembers: vi.fn() }));
// The AI panel has its own tests; here the ticket simply has no analysis.
vi.mock("../../services/aiService.ts", () => ({
  getTicketAnalysis: vi.fn(() => Promise.resolve(null)),
  requestTicketAnalysis: vi.fn(),
  applySuggestions: vi.fn(),
  getRecommendations: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(getTicket).mockResolvedValue(makeTicket());
  vi.mocked(listComments).mockResolvedValue(pageOf([]));
  vi.mocked(listAllMembers).mockResolvedValue(MEMBERS);
});

async function findTitle() {
  return screen.findByRole("heading", { level: 2, name: /VPN drops every hour/ });
}

function statusGroup() {
  return within(screen.getByRole("group", { name: "Change status" }));
}

describe("parseTicketNumber", () => {
  it.each([
    ["42", 42],
    ["2147483647", 2147483647],
    ["0", null],
    ["042", null],
    ["1e3", null],
    ["2147483648", null],
    ["abc", null],
    [undefined, null],
  ])("parses %j as %j", (value, expected) => {
    expect(parseTicketNumber(value)).toBe(expected);
  });
});

describe("TicketDetailPage", () => {
  it("shows the ticket and the moves the backend allows", async () => {
    renderTicketRoutes("/tickets/42", "SUPPORT_AGENT");

    await findTitle();
    expect(getTicket).toHaveBeenCalledWith(ORG_ID, 42, expect.any(AbortSignal));
    expect(screen.getByText(/Since Monday the VPN disconnects\.\s+Error 809\./)).toHaveClass(
      "prewrap",
    );
    expect(screen.getByText("emma.employee")).toBeInTheDocument();
    expect(
      statusGroup()
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toEqual(["Assign to me and start", "Wait for employee", "Resolve", "Close"]);
  });

  it("shows the SLA deadlines", async () => {
    vi.mocked(getTicket).mockResolvedValue(
      makeTicket({
        status: "WAITING_FOR_EMPLOYEE",
        sla: makeSla({
          firstRespondedAt: "2026-12-18T10:00:00Z",
          responseBreached: true,
          pausedAt: "2026-12-18T10:00:00Z",
        }),
      }),
    );
    renderTicketRoutes("/tickets/42", "EMPLOYEE");
    await findTitle();

    const response = screen.getByText(/, after the deadline$/);
    expect(response).toHaveClass("sla--danger");
    expect(screen.getByText("First response")).toBeInTheDocument();
    expect(screen.getByText(/^Paused while waiting for the employee/)).toHaveClass("sla--muted");
  });

  it("assigns the agent when starting work on an unassigned ticket", async () => {
    vi.mocked(updateTicket).mockResolvedValue(
      makeTicket({
        status: "IN_PROGRESS",
        assignee: ME,
        updatedAt: "2026-12-18T09:05:00Z",
        availableTransitions: ["OPEN", "WAITING_FOR_EMPLOYEE", "RESOLVED"],
      }),
    );
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/42", "SUPPORT_AGENT");
    await findTitle();

    await user.click(statusGroup().getByRole("button", { name: "Assign to me and start" }));

    expect(updateTicket).toHaveBeenCalledWith(ORG_ID, 42, {
      status: "IN_PROGRESS",
      assigneeId: ME_ID,
    });
    expect(await statusGroup().findByRole("button", { name: "Resolve" })).toBeInTheDocument();
    expect(screen.getAllByText("In progress").length).toBeGreaterThan(0);
  });

  it("asks before closing, and a requester withdraws", async () => {
    vi.mocked(getTicket).mockResolvedValue(makeTicket({ availableTransitions: ["CLOSED"] }));
    vi.mocked(updateTicket).mockResolvedValue(
      makeTicket({ status: "CLOSED", availableTransitions: [], closedAt: "2026-12-18T10:00:00Z" }),
    );
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/42", "EMPLOYEE");
    await findTitle();

    await user.click(statusGroup().getByRole("button", { name: "Withdraw" }));
    expect(updateTicket).not.toHaveBeenCalled();
    const dialog = screen.getByRole("alertdialog", { name: "Confirm closing" });
    await user.click(within(dialog).getByRole("button", { name: "Yes, withdraw" }));

    expect(updateTicket).toHaveBeenCalledWith(ORG_ID, 42, { status: "CLOSED" });
    expect(
      await screen.findByText("This ticket is closed. New comments are not possible."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Change status" })).not.toBeInTheDocument();
  });

  it("shows the backend's reason when a change is refused", async () => {
    vi.mocked(getTicket).mockResolvedValue(
      makeTicket({ status: "IN_PROGRESS", assignee: SAM, availableTransitions: ["RESOLVED"] }),
    );
    vi.mocked(updateTicket).mockRejectedValue(
      new ApiError(409, "INVALID_TRANSITION", "This status change is not allowed."),
    );
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/42", "SUPPORT_AGENT");
    await findTitle();

    await user.click(statusGroup().getByRole("button", { name: "Resolve" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This status change is not allowed.",
    );
  });

  it("gives employees no staff controls and no members request", async () => {
    vi.mocked(listComments).mockResolvedValue(pageOf([makeComment()]));
    renderTicketRoutes("/tickets/42", "EMPLOYEE");
    await findTitle();

    expect(await screen.findByText("Still happening.")).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Ticket details" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Internal note/)).not.toBeInTheDocument();
    expect(listAllMembers).not.toHaveBeenCalled();
  });

  it("lets the requester edit the text only while the ticket is open", async () => {
    vi.mocked(updateTicket).mockResolvedValue(
      makeTicket({ title: "VPN drops every hour on Wi-Fi", updatedAt: "2026-12-18T09:10:00Z" }),
    );
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/42", "EMPLOYEE");
    await findTitle();

    await user.click(screen.getByRole("button", { name: "Edit" }));
    const title = screen.getByLabelText("Title");
    await user.type(title, " on Wi-Fi");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(updateTicket).toHaveBeenCalledWith(ORG_ID, 42, {
      title: "VPN drops every hour on Wi-Fi",
    });
    expect(
      await screen.findByRole("heading", { level: 2, name: /VPN drops every hour on Wi-Fi/ }),
    ).toBeInTheDocument();
  });

  it("hides the requester's edit button once work has started", async () => {
    vi.mocked(getTicket).mockResolvedValue(makeTicket({ status: "IN_PROGRESS", assignee: SAM }));
    renderTicketRoutes("/tickets/42", "EMPLOYEE");
    await findTitle();

    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  });

  it("lets staff change details and sends only what changed", async () => {
    vi.mocked(updateTicket).mockResolvedValue(
      makeTicket({ priority: "HIGH", assignee: SAM, updatedAt: "2026-12-18T09:20:00Z" }),
    );
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/42", "ORG_ADMIN");
    await findTitle();
    const form = within(await screen.findByRole("form", { name: "Ticket details" }));
    const save = form.getByRole("button", { name: "Save details" });
    expect(save).toBeDisabled();

    const assignee = form.getByLabelText("Assignee");
    await waitFor(() => {
      expect(assignee).toBeEnabled();
    });
    // Only staff can be assignees.
    expect(within(assignee).getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Unassigned",
      "alice.admin",
      "sam.agent",
    ]);
    await user.selectOptions(form.getByLabelText("Priority"), "HIGH");
    await user.selectOptions(assignee, SAM_ID);
    await user.click(save);

    expect(updateTicket).toHaveBeenCalledWith(ORG_ID, 42, { priority: "HIGH", assigneeId: SAM_ID });
    await waitFor(() => {
      expect(screen.getAllByText("High").length).toBeGreaterThan(0);
    });
  });

  it("clears a field with null", async () => {
    vi.mocked(updateTicket).mockResolvedValue(makeTicket({ affectedService: null }));
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/42", "SUPPORT_AGENT");
    const form = within(await screen.findByRole("form", { name: "Ticket details" }));

    await user.clear(form.getByLabelText("Affected service"));
    await user.click(form.getByRole("button", { name: "Save details" }));

    expect(updateTicket).toHaveBeenCalledWith(ORG_ID, 42, { affectedService: null });
  });

  it("lets staff add an internal note and reloads ticket and comments", async () => {
    vi.mocked(addComment).mockResolvedValue(makeComment({ isInternal: true }));
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/42", "SUPPORT_AGENT");
    expect(await screen.findByText("No comments yet.")).toBeInTheDocument();
    vi.mocked(listComments).mockResolvedValue(
      pageOf([makeComment({ author: SAM, body: "Checked the logs.", isInternal: true })]),
    );

    await user.click(screen.getByRole("checkbox", { name: /Internal note/ }));
    await user.type(screen.getByLabelText("Internal note"), "Checked the logs.");
    await user.click(screen.getByRole("button", { name: "Add internal note" }));

    expect(addComment).toHaveBeenCalledWith(ORG_ID, 42, {
      body: "Checked the logs.",
      isInternal: true,
    });
    const comment = (await screen.findByText("Checked the logs.")).closest("li");
    expect(comment).toHaveClass("comment--internal");
    expect(within(comment as HTMLElement).getByText("Internal note")).toBeInTheDocument();
    expect(getTicket).toHaveBeenCalledTimes(2);
    expect(screen.getByLabelText("Comment")).toHaveValue("");
  });

  it("does not post an empty comment", async () => {
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/42", "EMPLOYEE");
    await findTitle();

    await user.click(screen.getByRole("button", { name: "Post comment" }));

    expect(screen.getByLabelText("Comment")).toHaveAccessibleDescription("Comment is required.");
    expect(addComment).not.toHaveBeenCalled();
  });

  it("loads the history when opened and names the people involved", async () => {
    vi.mocked(getTicketHistory).mockResolvedValue(
      pageOf([
        makeEvent(),
        makeEvent({
          id: "e2",
          actor: ME,
          action: "ticket.assignee_changed",
          changes: { assigneeId: { from: null, to: SAM_ID } },
        }),
      ]),
    );
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/42", "SUPPORT_AGENT");
    await findTitle();
    expect(getTicketHistory).not.toHaveBeenCalled();

    await user.click(screen.getByText("History"));

    expect(await screen.findByText(/created the ticket/)).toBeInTheDocument();
    expect(screen.getByText(/assigned the ticket to sam\.agent/)).toBeInTheDocument();
    expect(getTicketHistory).toHaveBeenCalledWith(ORG_ID, 42, 1, 100, expect.any(AbortSignal));
  });

  it("says a missing ticket was not found", async () => {
    vi.mocked(getTicket).mockRejectedValue(
      new ApiError(404, "TICKET_NOT_FOUND", "Ticket not found."),
    );
    renderTicketRoutes("/tickets/99");

    expect(await screen.findByRole("heading", { name: "Ticket not found" })).toBeInTheDocument();
  });

  it("does not request a malformed ticket number", async () => {
    renderTicketRoutes("/tickets/abc");

    expect(await screen.findByRole("heading", { name: "Ticket not found" })).toBeInTheDocument();
    expect(getTicket).not.toHaveBeenCalled();
  });

  it("offers a retry for other errors", async () => {
    vi.mocked(getTicket)
      .mockRejectedValueOnce(new ApiError(0, "NETWORK_ERROR", "Cannot reach the server."))
      .mockResolvedValueOnce(makeTicket());
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/42");

    await user.click(await screen.findByRole("button", { name: "Retry" }));

    expect(await findTitle()).toBeInTheDocument();
  });
});

describe("TicketDetailPage realtime", () => {
  it("reloads the ticket and comments when they change elsewhere", async () => {
    const realtime = fakeRealtime();
    renderTicketRoutes("/tickets/42", "SUPPORT_AGENT", realtime.value);
    await findTitle();
    await waitFor(() => {
      expect(listComments).toHaveBeenCalledTimes(1);
    });
    vi.mocked(getTicket).mockResolvedValue(makeTicket({ title: "VPN drops every hour (again)" }));

    act(() => {
      // Another ticket's events are ignored.
      realtime.emit({ type: "ticket.changed", ticketNumber: 7, updatedAt: "x" });
      realtime.emit({ type: "ticket.commented", ticketNumber: 7, isInternal: false });
    });
    expect(getTicket).toHaveBeenCalledTimes(1);

    act(() => {
      realtime.emit({ type: "ticket.changed", ticketNumber: 42, updatedAt: "x" });
      realtime.emit({ type: "ticket.commented", ticketNumber: 42, isInternal: false });
    });

    expect(
      await screen.findByRole("heading", { level: 2, name: /VPN drops every hour \(again\)/ }),
    ).toBeInTheDocument();
    expect(getTicket).toHaveBeenCalledTimes(2);
    await waitFor(() => {
      expect(listComments).toHaveBeenCalledTimes(2);
    });
  });

  it("reloads everything after a reconnect", async () => {
    const realtime = fakeRealtime();
    renderTicketRoutes("/tickets/42", "SUPPORT_AGENT", realtime.value);
    await findTitle();

    act(() => {
      realtime.emit({ type: "resync" });
    });

    await waitFor(() => {
      expect(getTicket).toHaveBeenCalledTimes(2);
    });
  });

  it("links staff to the ticket's incident", async () => {
    vi.mocked(getTicket).mockResolvedValue(
      makeTicket({ incident: { number: 3, title: "VPN outage", status: "IDENTIFIED" } }),
    );
    renderTicketRoutes("/tickets/42", "SUPPORT_AGENT");

    const link = await screen.findByRole("link", { name: "INC-3 VPN outage" });
    expect(link).toHaveAttribute("href", "/incidents/3");
    expect(screen.getByText("Identified")).toBeInTheDocument();
  });

  it("tells the requester the ticket is part of a known issue", async () => {
    vi.mocked(getTicket).mockResolvedValue(
      makeTicket({
        availableTransitions: [],
        incident: { number: 3, title: "VPN outage", status: "MONITORING" },
      }),
    );
    renderTicketRoutes("/tickets/42", "EMPLOYEE");

    expect(
      await screen.findByText("Part of a known issue: VPN outage (monitoring)"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /INC-3/ })).not.toBeInTheDocument();
  });
});
