import { apiRequest } from "../lib/api/client.ts";
import {
  invalidResponse,
  isNullableString,
  isOneOf,
  isPageOf,
  isRecord,
} from "../lib/api/validate.ts";
import {
  NOTIFICATION_KINDS,
  type AppNotification,
  type NotificationPage,
} from "../types/notification.ts";
import { isUserRef } from "./ticketService.ts";

export function isNotification(value: unknown): value is AppNotification {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    isOneOf(NOTIFICATION_KINDS, value.kind) &&
    typeof value.ticketNumber === "number" &&
    typeof value.ticketTitle === "string" &&
    (value.actor === null || isUserRef(value.actor)) &&
    isRecord(value.data) &&
    isNullableString(value.readAt) &&
    typeof value.createdAt === "string"
  );
}

function isNotificationPage(value: unknown): value is NotificationPage {
  return (
    isPageOf(value, isNotification) &&
    typeof (value as { unreadCount?: unknown }).unreadCount === "number"
  );
}

export interface NotificationQuery {
  page?: number;
  pageSize?: number;
  unread?: boolean;
}

export async function listNotifications(
  organizationId: string,
  { page = 1, pageSize = 20, unread = false }: NotificationQuery,
  signal?: AbortSignal,
): Promise<NotificationPage> {
  const params = new URLSearchParams({ page: String(page), pageSize: String(pageSize) });
  if (unread) params.set("unread", "true");
  const data = await apiRequest<unknown>(`/notifications?${params.toString()}`, {
    organizationId,
    ...(signal ? { signal } : {}),
  });
  if (!isNotificationPage(data)) throw invalidResponse();
  return data;
}

export async function markNotificationRead(organizationId: string, id: string): Promise<void> {
  await apiRequest<unknown>(`/notifications/${encodeURIComponent(id)}/read`, {
    method: "POST",
    organizationId,
  });
}

export async function markAllNotificationsRead(organizationId: string): Promise<void> {
  await apiRequest<unknown>("/notifications/read-all", { method: "POST", organizationId });
}
