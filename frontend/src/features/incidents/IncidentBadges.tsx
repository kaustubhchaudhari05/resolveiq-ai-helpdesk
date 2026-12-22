import type { IncidentSeverity, IncidentStatus } from "../../types/incident.ts";
import { INCIDENT_STATUS_LABELS, SEVERITY_LABELS } from "./labels.ts";

export function SeverityBadge({ severity }: { severity: IncidentSeverity }) {
  return (
    <span className={`badge badge--severity-${severity.toLowerCase()}`}>
      {SEVERITY_LABELS[severity]}
    </span>
  );
}

export function IncidentStatusBadge({ status }: { status: IncidentStatus }) {
  return (
    <span className={`badge badge--incident-${status.toLowerCase()}`}>
      {INCIDENT_STATUS_LABELS[status]}
    </span>
  );
}
