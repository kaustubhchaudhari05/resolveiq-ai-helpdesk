import { afterEach, describe, expect, it, vi } from "vitest";

import { ORGANIZATION_HEADER } from "../lib/api/client.ts";
import { makeNotification, notificationPage } from "../test/notificationFixtures.ts";
import { ORG_ID } from "../test/ticketFixtures.ts";
import {
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
} from "./notificationService.ts";

function stubFetch(body: unknown, status = 200) {
  const fetchMock = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(() =>
    Promise.resolve(
      new Response(status === 204 ? null : JSON.stringify(body), { status }),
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

describe("notification service", () => {
  it("lists notifications for the organization", async () => {
    const fetchMock = stubFetch(notificationPage([makeNotification()]));

    const page = await listNotifications(ORG_ID, { pageSize: 20 });

    expect(page.unreadCount).toBe(1);
    expect(page.items[0]?.ticketNumber).toBe(42);
    const { url, headers } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/notifications?page=1&pageSize=20");
    expect(headers[ORGANIZATION_HEADER]).toBe(ORG_ID);
  });

  it("can ask for unread ones only", async () => {
    const fetchMock = stubFetch(notificationPage([]));

    await listNotifications(ORG_ID, { page: 2, pageSize: 5, unread: true });

    expect(lastCall(fetchMock).url).toBe("/api/v1/notifications?page=2&pageSize=5&unread=true");
  });

  it("rejects an unexpected response", async () => {
    stubFetch({ items: [{ id: "x", kind: "something.else" }], total: 1, page: 1, pageSize: 20 });

    await expect(listNotifications(ORG_ID, {})).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
    });
  });

  it("marks one or all as read", async () => {
    const fetchMock = stubFetch(null, 204);

    await markNotificationRead(ORG_ID, "abc");
    expect(lastCall(fetchMock).url).toBe("/api/v1/notifications/abc/read");
    expect(lastCall(fetchMock).init.method).toBe("POST");

    await markAllNotificationsRead(ORG_ID);
    expect(lastCall(fetchMock).url).toBe("/api/v1/notifications/read-all");
  });
});
