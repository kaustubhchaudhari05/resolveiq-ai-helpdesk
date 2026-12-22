import type { UserRef } from "./ticket.ts";

export const NOTIFICATION_KINDS = [
  "ticket.assigned",
  "ticket.status_changed",
  "ticket.commented",
  "ticket.sla_breached",
] as const;
export type NotificationKind = (typeof NOTIFICATION_KINDS)[number];

/** Something that happened on a ticket (ids and statuses only, never its text). */
export interface AppNotification {
  id: string;
  kind: NotificationKind;
  ticketNumber: number;
  ticketTitle: string;
  /** null for the system (sla_breached) or a deleted user. */
  actor: UserRef | null;
  /** status_changed: {from, to}; commented: {isInternal}; sla_breached: {deadline}. */
  data: Record<string, unknown>;
  readAt: string | null;
  createdAt: string;
}

export interface NotificationPage {
  items: AppNotification[];
  total: number;
  unreadCount: number;
  page: number;
  pageSize: number;
}
