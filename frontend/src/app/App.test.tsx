import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { pathAfterSwitch } from "../features/organizations/OrganizationSwitcher.tsx";
import { SELECTED_ORGANIZATION_KEY } from "../features/organizations/selection.ts";
import { ApiError } from "../lib/api/client.ts";
import { getCurrentOrganization, getMe } from "../services/meService.ts";
import { getTicket, listComments, listTickets } from "../services/ticketService.ts";
import { FakeAuthClient, session } from "../test/fakeAuthClient.ts";
import type { Me } from "../types/me.ts";
import { App } from "./App.tsx";

vi.mock("../services/incidentService.ts", () => ({
  listIncidents: vi.fn(() => Promise.resolve({ items: [], total: 0, page: 1, pageSize: 20 })),
}));
vi.mock("../services/healthService.ts", () => ({
  getHealth: vi.fn(() => Promise.resolve({ status: "ok", checks: { database: "ok" } })),
}));
vi.mock("../services/notificationService.ts", () => ({
  listNotifications: vi.fn(() =>
    Promise.resolve({ items: [], total: 0, unreadCount: 0, page: 1, pageSize: 20 }),
  ),
  markNotificationRead: vi.fn(),
  markAllNotificationsRead: vi.fn(),
}));
vi.mock("../services/meService.ts", () => ({
  getMe: vi.fn(),
  getCurrentOrganization: vi.fn(),
}));
vi.mock("../services/ticketService.ts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../services/ticketService.ts")>()),
  listTickets: vi.fn(),
  getTicket: vi.fn(),
  listComments: vi.fn(),
}));

const ACME = "11111111-1111-1111-1111-111111111111";
const GLOBEX = "22222222-2222-2222-2222-222222222222";

function me(memberships: Me["memberships"] = []): Me {
  return {
    id: "u1",
    username: "alice.admin",
    email: "alice.admin@example.test",
    isSuperAdmin: false,
    memberships,
  };
}

const TWO_ORGS: Me["memberships"] = [
  { organizationId: ACME, organizationName: "Acme", organizationSlug: "acme", role: "ORG_ADMIN" },
  {
    organizationId: GLOBEX,
    organizationName: "Globex",
    organizationSlug: "globex",
    role: "EMPLOYEE",
  },
];

function organization(id: string) {
  const name = id === ACME ? "Acme" : "Globex";
  return { id, name, slug: name.toLowerCase(), createdAt: "2026", updatedAt: "2026" };
}

function signedInClient(): FakeAuthClient {
  const client = new FakeAuthClient();
  client.restoreResult = session("alice.admin");
  return client;
}

beforeEach(() => {
  vi.mocked(getCurrentOrganization).mockImplementation((id) => Promise.resolve(organization(id)));
});

afterEach(() => {
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
});

const EMPTY_PAGE = { items: [], total: 0, page: 1, pageSize: 20 };

describe("App", () => {
  it("renders the header, skip link, and asks to sign in", async () => {
    render(<App authClient={new FakeAuthClient()} />);

    expect(screen.getByRole("banner")).toHaveTextContent("ResolveIQ");
    expect(screen.getByRole("link", { name: "Skip to content" })).toHaveAttribute("href", "#main");
    expect(screen.getByRole("heading", { level: 1, name: "IT helpdesk" })).toBeInTheDocument();
    expect(await screen.findByText("API online")).toBeInTheDocument();
    expect(await screen.findByText("Sign in to see your organization's helpdesk.")).toBeVisible();
    expect(screen.queryByLabelText("Organization")).not.toBeInTheDocument();
    expect(getMe).not.toHaveBeenCalled();
  });

  it("shows the first organization and the user's role after sign-in", async () => {
    vi.mocked(getMe).mockResolvedValue(me(TWO_ORGS));

    render(<App authClient={signedInClient()} />);

    expect(await screen.findByRole("heading", { level: 2, name: "Acme" })).toBeInTheDocument();
    expect(screen.getByText("Organization admin")).toBeInTheDocument();
    expect(await screen.findByText("acme")).toBeInTheDocument();
    expect(getCurrentOrganization).toHaveBeenCalledWith(ACME, expect.any(AbortSignal));
  });

  it("switches organization and remembers the choice", async () => {
    vi.mocked(getMe).mockResolvedValue(me(TWO_ORGS));
    const user = userEvent.setup();
    render(<App authClient={signedInClient()} />);

    await user.selectOptions(await screen.findByLabelText("Organization"), "Globex");

    expect(await screen.findByRole("heading", { level: 2, name: "Globex" })).toBeInTheDocument();
    expect(screen.getByText("Employee")).toBeInTheDocument();
    expect(getCurrentOrganization).toHaveBeenLastCalledWith(GLOBEX, expect.any(AbortSignal));
    expect(window.localStorage.getItem(SELECTED_ORGANIZATION_KEY)).toBe(GLOBEX);
  });

  it("starts with the remembered organization if the user is still a member", async () => {
    window.localStorage.setItem(SELECTED_ORGANIZATION_KEY, GLOBEX);
    vi.mocked(getMe).mockResolvedValue(me(TWO_ORGS));

    render(<App authClient={signedInClient()} />);

    expect(await screen.findByRole("heading", { level: 2, name: "Globex" })).toBeInTheDocument();
  });

  it("ignores a remembered organization the user no longer belongs to", async () => {
    window.localStorage.setItem(SELECTED_ORGANIZATION_KEY, "33333333-3333-3333-3333-333333333333");
    vi.mocked(getMe).mockResolvedValue(me(TWO_ORGS));

    render(<App authClient={signedInClient()} />);

    expect(await screen.findByRole("heading", { level: 2, name: "Acme" })).toBeInTheDocument();
  });

  it("explains what to do without any membership", async () => {
    vi.mocked(getMe).mockResolvedValue(me([]));

    render(<App authClient={signedInClient()} />);

    expect(
      await screen.findByText(/You are not a member of any organization yet/),
    ).toBeInTheDocument();
    expect(screen.getByText("alice.admin@example.test")).toBeInTheDocument();
    expect(screen.queryByLabelText("Organization")).not.toBeInTheDocument();
    expect(getCurrentOrganization).not.toHaveBeenCalled();
  });

  it("shows a profile error with a working retry", async () => {
    vi.mocked(getMe)
      .mockRejectedValueOnce(new ApiError(503, "SERVICE_UNAVAILABLE", "Try again later."))
      .mockResolvedValueOnce(me(TWO_ORGS));
    const user = userEvent.setup();
    render(<App authClient={signedInClient()} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("Try again later.");
    await user.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByRole("heading", { level: 2, name: "Acme" })).toBeInTheDocument();
  });

  it("shows an organization error, e.g. after losing access", async () => {
    vi.mocked(getMe).mockResolvedValue(me(TWO_ORGS));
    vi.mocked(getCurrentOrganization).mockRejectedValue(
      new ApiError(403, "FORBIDDEN", "You are not a member of this organization."),
    );

    render(<App authClient={signedInClient()} />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "You are not a member of this organization.",
    );
  });

  it("returns to the signed-out view after sign-out", async () => {
    vi.mocked(getMe).mockResolvedValue(me(TWO_ORGS));
    const client = signedInClient();
    const user = userEvent.setup();
    render(<App authClient={client} />);
    await screen.findByRole("heading", { level: 2, name: "Acme" });

    await user.click(screen.getByRole("button", { name: "Sign out" }));

    await waitFor(() => {
      expect(screen.queryByLabelText("Organization")).not.toBeInTheDocument();
    });
    expect(screen.getAllByRole("button", { name: "Sign in" })).toHaveLength(2);
  });

  it("navigates to the ticket list from the header", async () => {
    vi.mocked(getMe).mockResolvedValue(me(TWO_ORGS));
    vi.mocked(listTickets).mockResolvedValue(EMPTY_PAGE);
    const user = userEvent.setup();
    render(<App authClient={signedInClient()} />);

    const nav = await screen.findByRole("navigation", { name: "Main" });
    await user.click(within(nav).getByRole("link", { name: "Tickets" }));

    expect(await screen.findByRole("heading", { level: 2, name: "Tickets" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/tickets");
    expect(listTickets).toHaveBeenCalledWith(ACME, expect.anything(), expect.any(AbortSignal));
  });

  it("opens a deep link after the session is restored", async () => {
    window.history.replaceState(null, "", "/tickets/5");
    vi.mocked(getMe).mockResolvedValue(me(TWO_ORGS));
    vi.mocked(getTicket).mockRejectedValue(new ApiError(404, "TICKET_NOT_FOUND", "Not found."));

    render(<App authClient={signedInClient()} />);

    expect(await screen.findByRole("heading", { name: "Ticket not found" })).toBeInTheDocument();
    expect(getTicket).toHaveBeenCalledWith(ACME, 5, expect.any(AbortSignal));
  });

  it("leaves a ticket page when switching organization", async () => {
    window.history.replaceState(null, "", "/tickets/5");
    vi.mocked(getMe).mockResolvedValue(me(TWO_ORGS));
    vi.mocked(getTicket).mockRejectedValue(new ApiError(404, "TICKET_NOT_FOUND", "Not found."));
    vi.mocked(listComments).mockResolvedValue(EMPTY_PAGE);
    vi.mocked(listTickets).mockResolvedValue(EMPTY_PAGE);
    const user = userEvent.setup();
    render(<App authClient={signedInClient()} />);
    await screen.findByRole("heading", { name: "Ticket not found" });

    await user.selectOptions(screen.getByLabelText("Organization"), "Globex");

    expect(
      await screen.findByRole("heading", { level: 2, name: "My tickets" }),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe("/tickets");
    expect(listTickets).toHaveBeenCalledWith(GLOBEX, expect.anything(), expect.any(AbortSignal));
  });

  it("leaves organization-specific pages when switching", () => {
    expect(pathAfterSwitch("/tickets/5")).toBe("/tickets");
    expect(pathAfterSwitch("/tickets?page=2")).toBe("/tickets");
    expect(pathAfterSwitch("/knowledge/dddddddd-0000-0000-0000-000000000001")).toBe("/knowledge");
    expect(pathAfterSwitch("/knowledge")).toBe("/knowledge");
    expect(pathAfterSwitch("/incidents/3")).toBe("/incidents");
    expect(pathAfterSwitch("/ask")).toBeNull();
    expect(pathAfterSwitch("/")).toBeNull();
  });

  it("offers incidents to staff only", async () => {
    window.localStorage.setItem(SELECTED_ORGANIZATION_KEY, GLOBEX);
    window.history.replaceState(null, "", "/incidents");
    vi.mocked(getMe).mockResolvedValue(me(TWO_ORGS));
    const user = userEvent.setup();
    render(<App authClient={signedInClient()} />);

    // Globex: employee.
    expect(await screen.findByRole("heading", { name: "Not available" })).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).queryByRole("link", { name: "Incidents" })).not.toBeInTheDocument();

    // Acme: admin.
    await user.selectOptions(screen.getByLabelText("Organization"), "Acme");
    expect(await screen.findByRole("link", { name: "Incidents" })).toBeInTheDocument();
    expect(await screen.findByText("No open incidents.")).toBeInTheDocument();
  });

  it("shows a not-found page for unknown paths", async () => {
    window.history.replaceState(null, "", "/nowhere");
    vi.mocked(getMe).mockResolvedValue(me(TWO_ORGS));

    render(<App authClient={signedInClient()} />);

    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});
