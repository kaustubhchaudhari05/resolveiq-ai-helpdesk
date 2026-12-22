import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Route } from "react-router";

import {
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
} from "../../services/notificationService.ts";
import { fakeRealtime } from "../../test/fakeRealtime.ts";
import {
  makeNotification,
  NOTIFICATION_ID,
  notificationPage,
} from "../../test/notificationFixtures.ts";
import { renderInWorkspace } from "../../test/renderWorkspace.tsx";
import { ORG_ID } from "../../test/ticketFixtures.ts";
import type { RealtimeContextValue } from "../realtime/realtimeContext.ts";
import { BELL_POLL_MS, NotificationBell } from "./NotificationBell.tsx";

vi.mock("../../services/notificationService.ts", () => ({
  listNotifications: vi.fn(),
  markNotificationRead: vi.fn(),
  markAllNotificationsRead: vi.fn(),
}));

const READ = makeNotification({
  id: "nnnnnnnn-0000-0000-0000-000000000002",
  kind: "ticket.commented",
  ticketNumber: 7,
  data: { isInternal: false },
  readAt: "2026-12-22T09:00:00Z",
});

function renderBell(realtime: RealtimeContextValue | null = null) {
  return renderInWorkspace(
    "/",
    "EMPLOYEE",
    <>
      <Route path="/" element={<NotificationBell />} />
      <Route
        path="/tickets/:number"
        element={
          <>
            <NotificationBell />
            <p>Ticket page</p>
          </>
        }
      />
    </>,
    realtime,
  );
}

async function openPanel() {
  await userEvent.click(await screen.findByRole("button", { name: /Notifications, 1 unread/ }));
  return within(screen.getByRole("region", { name: "Notifications" }));
}

beforeEach(() => {
  vi.mocked(listNotifications).mockResolvedValue(notificationPage([makeNotification(), READ]));
  vi.mocked(markNotificationRead).mockResolvedValue();
  vi.mocked(markAllNotificationsRead).mockResolvedValue();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("NotificationBell", () => {
  it("shows the unread count and lists the latest notifications", async () => {
    renderBell();

    const panel = await openPanel();

    expect(listNotifications).toHaveBeenCalledWith(ORG_ID, { pageSize: 20 }, expect.anything());
    const links = panel.getAllByRole("link");
    expect(links[0]).toHaveTextContent("sam.agent moved #42 to Resolved (unread)");
    expect(links[0]).toHaveAttribute("href", "/tickets/42");
    expect(links[1]).toHaveTextContent("sam.agent commented on #7");
    expect(links[1]).not.toHaveTextContent("(unread)");
    expect(screen.getByRole("button", { name: /Notifications/ })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it("opens the ticket and marks the notification read", async () => {
    vi.mocked(listNotifications)
      .mockResolvedValueOnce(notificationPage([makeNotification(), READ]))
      .mockResolvedValue(notificationPage([makeNotification({ readAt: "x" }), READ]));
    renderBell();
    const panel = await openPanel();

    await userEvent.click(panel.getAllByRole("link")[0] as HTMLElement);

    expect(await screen.findByText("Ticket page")).toBeInTheDocument();
    expect(markNotificationRead).toHaveBeenCalledWith(ORG_ID, NOTIFICATION_ID);
    expect(await screen.findByRole("button", { name: "Notifications" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Notifications" })).not.toBeInTheDocument();
  });

  it("marks all as read", async () => {
    renderBell();
    const panel = await openPanel();
    vi.mocked(listNotifications).mockResolvedValue(notificationPage([READ]));

    await userEvent.click(panel.getByRole("button", { name: "Mark all as read" }));

    expect(markAllNotificationsRead).toHaveBeenCalledWith(ORG_ID);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument();
    });
  });

  it("says when marking fails", async () => {
    vi.mocked(markAllNotificationsRead).mockRejectedValue(new Error("down"));
    renderBell();
    const panel = await openPanel();

    await userEvent.click(panel.getByRole("button", { name: "Mark all as read" }));

    expect(await panel.findByRole("alert")).toHaveTextContent("That did not work");
  });

  it("shows an empty state", async () => {
    vi.mocked(listNotifications).mockResolvedValue(notificationPage([]));
    renderBell();

    await userEvent.click(await screen.findByRole("button", { name: "Notifications" }));

    expect(screen.getByText("No notifications yet.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark all as read" })).not.toBeInTheDocument();
  });

  it("closes with Escape and returns focus to the bell", async () => {
    renderBell();
    await openPanel();

    await userEvent.keyboard("{Escape}");

    expect(screen.queryByRole("region", { name: "Notifications" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Notifications/ })).toHaveFocus();
  });

  it("reloads when a notification arrives over the socket", async () => {
    const realtime = fakeRealtime("live");
    renderBell(realtime.value);
    await screen.findByRole("button", { name: /1 unread/ });
    vi.mocked(listNotifications).mockResolvedValue(
      notificationPage([makeNotification({ id: "new" }), makeNotification(), READ]),
    );

    act(() => {
      realtime.emit({ type: "notification.created", notificationId: "new" });
    });

    expect(await screen.findByRole("button", { name: /2 unread/ })).toBeInTheDocument();
  });

  it("polls only while the socket is down", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const offline = renderBell();
    await screen.findByRole("button", { name: /1 unread/ });
    await act(() => vi.advanceTimersByTimeAsync(BELL_POLL_MS));
    expect(listNotifications).toHaveBeenCalledTimes(2);
    offline.unmount();
    vi.mocked(listNotifications).mockClear();

    renderBell(fakeRealtime("live").value);
    await screen.findByRole("button", { name: /1 unread/ });
    await act(() => vi.advanceTimersByTimeAsync(BELL_POLL_MS * 2));
    expect(listNotifications).toHaveBeenCalledTimes(1);
  });
});
