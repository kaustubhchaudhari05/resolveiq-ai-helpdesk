import {
  INCIDENT_DESCRIPTION_MAX_LENGTH,
  INCIDENT_SERVICE_MAX_LENGTH,
  INCIDENT_TITLE_MAX_LENGTH,
  type CreateIncidentInput,
  type IncidentSeverity,
} from "../../types/incident.ts";
import type { Member } from "../../types/ticket.ts";
import { isStaffRole } from "../tickets/workspace.ts";

export interface IncidentFormValues {
  title: string;
  description: string;
  affectedService: string;
  severity: IncidentSeverity;
  /** "" = no owner. */
  ownerId: string;
}

export type IncidentFormErrors = Partial<
  Record<"title" | "description" | "affectedService", string>
>;

export const EMPTY_INCIDENT: IncidentFormValues = {
  title: "",
  description: "",
  affectedService: "",
  severity: "SEV3",
  ownerId: "",
};

/** Same rules as the backend (trimmed lengths). */
export function validateIncident(values: IncidentFormValues): IncidentFormErrors {
  const errors: IncidentFormErrors = {};
  const title = values.title.trim();
  if (title === "") errors.title = "Enter a title.";
  else if (title.length > INCIDENT_TITLE_MAX_LENGTH)
    errors.title = `Use at most ${String(INCIDENT_TITLE_MAX_LENGTH)} characters.`;
  const description = values.description.trim();
  if (description === "") errors.description = "Describe the disruption.";
  else if (description.length > INCIDENT_DESCRIPTION_MAX_LENGTH)
    errors.description = `Use at most ${String(INCIDENT_DESCRIPTION_MAX_LENGTH)} characters.`;
  if (values.affectedService.trim().length > INCIDENT_SERVICE_MAX_LENGTH)
    errors.affectedService = `Use at most ${String(INCIDENT_SERVICE_MAX_LENGTH)} characters.`;
  return errors;
}

export function toCreateIncidentInput(values: IncidentFormValues): CreateIncidentInput {
  const service = values.affectedService.trim();
  return {
    title: values.title.trim(),
    description: values.description.trim(),
    severity: values.severity,
    ...(service ? { affectedService: service } : {}),
    ...(values.ownerId ? { ownerId: values.ownerId } : {}),
  };
}

/** Members who may own an incident (incident:manage = staff roles). */
export function possibleOwners(members: readonly Member[]): Member[] {
  return members.filter((member) => isStaffRole(member.role));
}

export function memberLabel(member: Member): string {
  return member.username ?? member.email ?? member.userId;
}
