import type { IncidentSeverity, IncidentStatus } from "../../types/incident.ts";

export const SEVERITY_LABELS: Record<IncidentSeverity, string> = {
  SEV1: "SEV1 · critical",
  SEV2: "SEV2 · major",
  SEV3: "SEV3 · minor",
  SEV4: "SEV4 · low",
};

export const INCIDENT_STATUS_LABELS: Record<IncidentStatus, string> = {
  INVESTIGATING: "Investigating",
  IDENTIFIED: "Identified",
  MONITORING: "Monitoring",
  RESOLVED: "Resolved",
};

export function incidentName(number: number): string {
  return `INC-${String(number)}`;
}

/** "12, 15 #18" → [12, 15, 18]; null when any part is not a ticket number. */
export function parseTicketNumbers(text: string): number[] | null {
  const parts = text.split(/[\s,]+/).filter((part) => part !== "");
  if (parts.length === 0) return null;
  const numbers: number[] = [];
  for (const part of parts) {
    const match = /^#?([1-9]\d{0,9})$/.exec(part);
    if (!match?.[1]) return null;
    const number = Number(match[1]);
    if (number > 2_147_483_647) return null;
    if (!numbers.includes(number)) numbers.push(number);
  }
  return numbers;
}
