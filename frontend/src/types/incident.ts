import type { TicketSummary, UserRef } from "./ticket.ts";

export const INCIDENT_SEVERITIES = ["SEV1", "SEV2", "SEV3", "SEV4"] as const;
export type IncidentSeverity = (typeof INCIDENT_SEVERITIES)[number];

export const INCIDENT_STATUSES = ["INVESTIGATING", "IDENTIFIED", "MONITORING", "RESOLVED"] as const;
export type IncidentStatus = (typeof INCIDENT_STATUSES)[number];
export const OPEN_INCIDENT_STATUSES: readonly IncidentStatus[] = [
  "INVESTIGATING",
  "IDENTIFIED",
  "MONITORING",
];

/** Same limits as the backend (incidents/models.py). */
export const INCIDENT_TITLE_MAX_LENGTH = 200;
export const INCIDENT_DESCRIPTION_MAX_LENGTH = 10_000;
export const INCIDENT_SERVICE_MAX_LENGTH = 200;
/** Tickets linked in one request. */
export const MAX_LINK = 50;

/** An item of GET /incidents. */
export interface IncidentSummary {
  id: string;
  number: number;
  title: string;
  affectedService: string | null;
  severity: IncidentSeverity;
  status: IncidentStatus;
  owner: UserRef | null;
  createdBy: UserRef | null;
  createdAt: string;
  updatedAt: string;
  resolvedAt: string | null;
  linkedTicketCount: number;
  openTicketCount: number;
}

/** GET /incidents/{number}. */
export interface Incident extends IncidentSummary {
  description: string;
}

/** PATCH /incidents/{number}. */
export interface IncidentUpdate extends Incident {
  resolvedTicketNumbers: number[];
}

export interface CreateIncidentInput {
  title: string;
  description: string;
  affectedService?: string;
  severity: IncidentSeverity;
  ownerId?: string;
}

/** PATCH body: only the fields that change. null clears a nullable field. */
export interface IncidentChanges {
  title?: string;
  description?: string;
  affectedService?: string | null;
  severity?: IncidentSeverity;
  ownerId?: string | null;
  status?: IncidentStatus;
  /** Only with status RESOLVED: also resolve every open linked ticket. */
  resolveLinkedTickets?: boolean;
}

export interface SuggestedTickets {
  items: TicketSummary[];
}
