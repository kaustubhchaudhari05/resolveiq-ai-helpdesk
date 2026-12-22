import { isOneOf } from "../../lib/api/validate.ts";
import type { AppNotification } from "../../types/notification.ts";
import { TICKET_STATUSES } from "../../types/ticket.ts";
import { STATUS_LABELS, userLabel } from "../tickets/labels.ts";

/** One line saying what happened, e.g. "sam moved #12 to Resolved". */
export function describeNotification(notification: AppNotification): string {
  const who = notification.actor === null ? "Someone" : userLabel(notification.actor);
  const ticket = `#${String(notification.ticketNumber)}`;
  switch (notification.kind) {
    case "ticket.assigned":
      return `${who} assigned ${ticket} to you`;
    case "ticket.status_changed": {
      const to = notification.data.to;
      return isOneOf(TICKET_STATUSES, to)
        ? `${who} moved ${ticket} to ${STATUS_LABELS[to]}`
        : `${who} changed the status of ${ticket}`;
    }
    case "ticket.commented":
      return notification.data.isInternal === true
        ? `${who} added an internal note to ${ticket}`
        : `${who} commented on ${ticket}`;
    case "ticket.sla_breached":
      return notification.data.deadline === "response"
        ? `${ticket} missed its first-response deadline`
        : `${ticket} missed its resolution deadline`;
  }
}

/** The badge text: hidden at zero, capped at 99+. */
export function unreadBadge(count: number): string | null {
  if (count <= 0) return null;
  return count > 99 ? "99+" : String(count);
}
