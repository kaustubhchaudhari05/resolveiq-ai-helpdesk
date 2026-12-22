import type { IncidentStatus } from "./incident.ts";
import type { OrgRole } from "./me.ts";

export const TICKET_STATUSES = [
  "OPEN",
  "IN_PROGRESS",
  "WAITING_FOR_EMPLOYEE",
  "RESOLVED",
  "CLOSED",
] as const;
export type TicketStatus = (typeof TICKET_STATUSES)[number];

export const TICKET_PRIORITIES = ["LOW", "MEDIUM", "HIGH", "CRITICAL"] as const;
export type TicketPriority = (typeof TICKET_PRIORITIES)[number];

export const TICKET_CATEGORIES = [
  "HARDWARE",
  "SOFTWARE",
  "NETWORK",
  "ACCESS",
  "EMAIL",
  "OTHER",
] as const;
export type TicketCategory = (typeof TICKET_CATEGORIES)[number];

export const TICKET_SORTS = [
  "-createdAt",
  "createdAt",
  "-updatedAt",
  "updatedAt",
  "-priority",
  "priority",
  "-number",
  "number",
  "resolutionDueAt",
  "-resolutionDueAt",
] as const;
export type TicketSort = (typeof TICKET_SORTS)[number];

export const TICKET_ACTIONS = [
  "ticket.created",
  "ticket.updated",
  "ticket.assignee_changed",
  "ticket.status_changed",
  "ticket.ai_suggestion_applied",
  "ticket.sla_breached",
  "ticket.incident_changed",
] as const;
export type TicketAction = (typeof TICKET_ACTIONS)[number];

/** Same limits as the backend (tickets/models.py). */
export const TITLE_MAX_LENGTH = 200;
export const TEXT_MAX_LENGTH = 10_000;
export const AFFECTED_SERVICE_MAX_LENGTH = 200;

export interface UserRef {
  id: string;
  username: string | null;
  email: string | null;
}

/** SLA filter of GET /tickets. */
export const SLA_FILTERS = ["breached", "due_soon"] as const;
export type SlaFilter = (typeof SLA_FILTERS)[number];

/** Deadlines; while pausedAt is set the resolution deadline moves on by the waiting time. */
export interface TicketSla {
  firstResponseDueAt: string;
  resolutionDueAt: string;
  firstRespondedAt: string | null;
  pausedAt: string | null;
  responseBreached: boolean;
  resolutionBreached: boolean;
}

/** An item of GET /tickets. */
export interface TicketSummary {
  id: string;
  number: number;
  title: string;
  category: TicketCategory | null;
  affectedService: string | null;
  priority: TicketPriority;
  status: TicketStatus;
  requester: UserRef;
  assignee: UserRef | null;
  createdAt: string;
  updatedAt: string;
  resolvedAt: string | null;
  closedAt: string | null;
  sla: TicketSla;
  /** The incident the ticket is part of (requesters see only this note). */
  incident: TicketIncidentRef | null;
}

export interface TicketIncidentRef {
  number: number;
  title: string;
  status: IncidentStatus;
}

/** GET /tickets/{number}. */
export interface Ticket extends TicketSummary {
  description: string;
  availableTransitions: TicketStatus[];
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  pageSize: number;
}

export interface TicketComment {
  id: string;
  author: UserRef;
  body: string;
  isInternal: boolean;
  createdAt: string;
}

/**
 * A ticket history entry. Ticket text changes appear as {"changed": true}.
 * actor is null for system events (a missed SLA deadline).
 */
export interface TicketEvent {
  id: string;
  action: TicketAction;
  actor: UserRef | null;
  changes: Record<string, unknown>;
  createdAt: string;
}

/** An item of GET /organization/members. */
export interface Member {
  membershipId: string;
  userId: string;
  username: string | null;
  email: string | null;
  role: OrgRole;
}

export interface TicketListQuery {
  page?: number;
  pageSize?: number;
  status?: readonly TicketStatus[];
  priority?: readonly TicketPriority[];
  category?: readonly TicketCategory[];
  /** "me", "none" or a user id. */
  assignee?: string;
  requester?: "me";
  sla?: SlaFilter;
  sort?: TicketSort;
}

export interface CreateTicketInput {
  title: string;
  description: string;
  category?: TicketCategory;
  affectedService?: string;
  priority?: TicketPriority;
}

/** PATCH body: only the fields that change. null clears a nullable field. */
export interface TicketChanges {
  title?: string;
  description?: string;
  category?: TicketCategory | null;
  affectedService?: string | null;
  priority?: TicketPriority;
  assigneeId?: string | null;
  status?: TicketStatus;
}
