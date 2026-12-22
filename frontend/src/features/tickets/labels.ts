import type {
  TicketCategory,
  TicketPriority,
  TicketSort,
  TicketStatus,
  UserRef,
} from "../../types/ticket.ts";

export const STATUS_LABELS: Record<TicketStatus, string> = {
  OPEN: "Open",
  IN_PROGRESS: "In progress",
  WAITING_FOR_EMPLOYEE: "Waiting for employee",
  RESOLVED: "Resolved",
  CLOSED: "Closed",
};

export const PRIORITY_LABELS: Record<TicketPriority, string> = {
  LOW: "Low",
  MEDIUM: "Medium",
  HIGH: "High",
  CRITICAL: "Critical",
};

export const CATEGORY_LABELS: Record<TicketCategory, string> = {
  HARDWARE: "Hardware",
  SOFTWARE: "Software",
  NETWORK: "Network",
  ACCESS: "Access",
  EMAIL: "Email",
  OTHER: "Other",
};

export const SORT_LABELS: Record<TicketSort, string> = {
  "-createdAt": "Newest first",
  createdAt: "Oldest first",
  "-updatedAt": "Recently updated",
  updatedAt: "Least recently updated",
  "-priority": "Highest priority",
  priority: "Lowest priority",
  "-number": "Number, high to low",
  number: "Number, low to high",
  resolutionDueAt: "Resolution due soonest",
  "-resolutionDueAt": "Resolution due latest",
};

export function userLabel(user: UserRef | null): string {
  if (user === null) return "Unassigned";
  return user.username ?? user.email ?? "Unknown user";
}

/**
 * Button text for moving a ticket from `from` to `to`. A requester (not staff)
 * closing an open ticket withdraws it.
 */
export function transitionLabel(from: TicketStatus, to: TicketStatus, isStaff: boolean): string {
  switch (to) {
    case "OPEN":
      return "Move back to open";
    case "IN_PROGRESS":
      if (from === "RESOLVED") return "Reopen";
      if (from === "WAITING_FOR_EMPLOYEE") return "Resume work";
      return "Start work";
    case "WAITING_FOR_EMPLOYEE":
      return "Wait for employee";
    case "RESOLVED":
      return "Resolve";
    case "CLOSED":
      return from === "OPEN" && !isStaff ? "Withdraw" : "Close";
  }
}

const DATE_TIME = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export function formatDateTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : DATE_TIME.format(date);
}
