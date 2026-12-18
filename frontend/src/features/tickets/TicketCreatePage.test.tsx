import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../../lib/api/client.ts";
import { createTicket, getTicket } from "../../services/ticketService.ts";
import { renderTicketRoutes } from "../../test/renderTicketRoutes.tsx";
import { makeTicket, ORG_ID } from "../../test/ticketFixtures.ts";

vi.mock("../../services/ticketService.ts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/ticketService.ts")>()),
  createTicket: vi.fn(),
  getTicket: vi.fn(),
  listComments: vi.fn(() => new Promise(() => undefined)),
}));

describe("TicketCreatePage", () => {
  it("shows field errors and does not submit an empty form", async () => {
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/new", "EMPLOYEE");

    await user.click(screen.getByRole("button", { name: "Create ticket" }));

    expect(screen.getByLabelText("Title")).toHaveAccessibleDescription("Title is required.");
    expect(screen.getByLabelText("Title")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Description")).toHaveAccessibleDescription(
      /Description is required\./,
    );
    expect(createTicket).not.toHaveBeenCalled();
  });

  it("hides priority from employees and opens the new ticket after creating it", async () => {
    vi.mocked(createTicket).mockResolvedValue(makeTicket({ number: 7 }));
    vi.mocked(getTicket).mockResolvedValue(makeTicket({ number: 7 }));
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/new", "EMPLOYEE");
    expect(screen.queryByLabelText("Priority")).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("Title"), "  Printer jam  ");
    await user.type(screen.getByLabelText("Description"), "Paper stuck on floor 2.");
    await user.selectOptions(screen.getByLabelText("Category"), "HARDWARE");
    await user.click(screen.getByRole("button", { name: "Create ticket" }));

    expect(createTicket).toHaveBeenCalledWith(ORG_ID, {
      title: "Printer jam",
      description: "Paper stuck on floor 2.",
      category: "HARDWARE",
    });
    expect(await screen.findByTestId("location")).toHaveTextContent("/tickets/7");
  });

  it("lets staff set the priority", async () => {
    vi.mocked(createTicket).mockResolvedValue(makeTicket());
    vi.mocked(getTicket).mockResolvedValue(makeTicket());
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/new", "SUPPORT_AGENT");

    await user.type(screen.getByLabelText("Title"), "Outage");
    await user.type(screen.getByLabelText("Description"), "Mail is down.");
    await user.selectOptions(screen.getByLabelText("Priority"), "CRITICAL");
    await user.type(screen.getByLabelText("Affected service (optional)"), "Exchange");
    await user.click(screen.getByRole("button", { name: "Create ticket" }));

    expect(createTicket).toHaveBeenCalledWith(ORG_ID, {
      title: "Outage",
      description: "Mail is down.",
      affectedService: "Exchange",
      priority: "CRITICAL",
    });
  });

  it("shows server errors and keeps the input", async () => {
    vi.mocked(createTicket).mockRejectedValue(
      new ApiError(422, "VALIDATION_ERROR", "The request is invalid.", null, {
        fields: [{ field: "body.title", message: "String should have at most 200 characters" }],
      }),
    );
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/new", "EMPLOYEE");

    await user.type(screen.getByLabelText("Title"), "Title");
    await user.type(screen.getByLabelText("Description"), "Text");
    await user.click(screen.getByRole("button", { name: "Create ticket" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("The request is invalid.");
    expect(screen.getByLabelText("Title")).toHaveAccessibleDescription(
      "String should have at most 200 characters",
    );
    expect(screen.getByLabelText("Title")).toHaveValue("Title");
    expect(screen.getByRole("button", { name: "Create ticket" })).toBeEnabled();
  });
});
