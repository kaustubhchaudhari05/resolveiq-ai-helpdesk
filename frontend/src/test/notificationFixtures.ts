import type { AppNotification, NotificationPage } from "../types/notification.ts";
import { SAM } from "./ticketFixtures.ts";

export const NOTIFICATION_ID = "nnnnnnnn-0000-0000-0000-000000000001";

export function makeNotification(overrides: Partial<AppNotification> = {}): AppNotification {
  return {
    id: NOTIFICATION_ID,
    kind: "ticket.status_changed",
    ticketNumber: 42,
    ticketTitle: "VPN drops every hour",
    actor: SAM,
    data: { from: "IN_PROGRESS", to: "RESOLVED" },
    readAt: null,
    createdAt: "2026-12-22T09:30:00Z",
    ...overrides,
  };
}

export function notificationPage(
  items: AppNotification[],
  unreadCount = items.filter((item) => item.readAt === null).length,
): NotificationPage {
  return { items, total: items.length, unreadCount, page: 1, pageSize: 20 };
}
