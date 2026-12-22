import type { Incident, IncidentSummary } from "../types/incident.ts";
import { ME, SAM } from "./ticketFixtures.ts";

export const INCIDENT_ID = "iiiiiiii-0000-0000-0000-000000000003";

export function makeIncident(overrides: Partial<Incident> = {}): Incident {
  return {
    id: INCIDENT_ID,
    number: 3,
    title: "VPN outage",
    description: "VPN gateway rejects logins.",
    affectedService: "VPN",
    severity: "SEV2",
    status: "INVESTIGATING",
    owner: SAM,
    createdBy: ME,
    createdAt: "2026-12-22T09:00:00Z",
    updatedAt: "2026-12-22T09:05:00Z",
    resolvedAt: null,
    linkedTicketCount: 1,
    openTicketCount: 1,
    ...overrides,
  };
}

/** An item of GET /incidents (no description). */
export function makeIncidentSummary(overrides: Partial<Incident> = {}): IncidentSummary {
  const summary: Partial<Incident> = makeIncident(overrides);
  delete summary.description;
  return summary as IncidentSummary;
}
