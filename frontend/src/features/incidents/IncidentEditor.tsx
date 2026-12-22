import { useState, type SubmitEvent } from "react";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { FormField } from "../../components/FormField.tsx";
import { useAction } from "../../hooks/useAction.ts";
import { fieldErrorsOf } from "../../lib/api/fieldErrors.ts";
import { isOneOf } from "../../lib/api/validate.ts";
import { updateIncident } from "../../services/incidentService.ts";
import {
  INCIDENT_DESCRIPTION_MAX_LENGTH,
  INCIDENT_SERVICE_MAX_LENGTH,
  INCIDENT_SEVERITIES,
  INCIDENT_TITLE_MAX_LENGTH,
  type Incident,
  type IncidentChanges,
} from "../../types/incident.ts";
import type { Member } from "../../types/ticket.ts";
import { useWorkspace } from "../tickets/workspace.ts";
import {
  memberLabel,
  possibleOwners,
  validateIncident,
  type IncidentFormErrors,
  type IncidentFormValues,
} from "./incidentForm.ts";
import { SEVERITY_LABELS } from "./labels.ts";

function valuesOf(incident: Incident): IncidentFormValues {
  return {
    title: incident.title,
    description: incident.description,
    affectedService: incident.affectedService ?? "",
    severity: incident.severity,
    ownerId: incident.owner?.id ?? "",
  };
}

/** Only the fields that differ from the saved incident; null clears. */
export function incidentDiff(incident: Incident, values: IncidentFormValues): IncidentChanges {
  const changes: IncidentChanges = {};
  const title = values.title.trim();
  if (title !== incident.title) changes.title = title;
  const description = values.description.trim();
  if (description !== incident.description) changes.description = description;
  const service = values.affectedService.trim() || null;
  if (service !== incident.affectedService) changes.affectedService = service;
  if (values.severity !== incident.severity) changes.severity = values.severity;
  const ownerId = values.ownerId || null;
  if (ownerId !== (incident.owner?.id ?? null)) changes.ownerId = ownerId;
  return changes;
}

/** Edit form for title, description, service, severity and owner. */
export function IncidentEditor({
  incident,
  members,
  onSaved,
  onCancel,
}: {
  incident: Incident;
  members: readonly Member[];
  onSaved: (incident: Incident) => void;
  onCancel: () => void;
}) {
  const { organizationId } = useWorkspace();
  const [values, setValues] = useState(() => valuesOf(incident));
  const [errors, setErrors] = useState<IncidentFormErrors>({});
  const action = useAction();
  const owners = possibleOwners(members);
  // Keep a current owner in the list even if their role changed meanwhile.
  const ownerMissing =
    incident.owner !== null && !owners.some((member) => member.userId === incident.owner?.id);

  const set = <K extends keyof IncidentFormValues>(name: K, value: IncidentFormValues[K]) => {
    setValues((previous) => ({ ...previous, [name]: value }));
  };

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found = validateIncident(values);
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    const changes = incidentDiff(incident, values);
    if (Object.keys(changes).length === 0) {
      onCancel();
      return;
    }
    action.run(
      () => updateIncident(organizationId, incident.number, changes),
      (updated) => {
        onSaved(updated);
      },
    );
  };

  const serverErrors = fieldErrorsOf(action.error);

  return (
    <form className="form" noValidate onSubmit={handleSubmit} aria-label="Edit incident">
      {action.message && <ErrorNotice message={action.message} />}
      <FormField label="Title" error={errors.title ?? serverErrors.title}>
        {(props) => (
          <input
            {...props}
            type="text"
            value={values.title}
            maxLength={INCIDENT_TITLE_MAX_LENGTH}
            onChange={(event) => {
              set("title", event.target.value);
            }}
          />
        )}
      </FormField>
      <FormField label="Description" error={errors.description ?? serverErrors.description}>
        {(props) => (
          <textarea
            {...props}
            rows={6}
            value={values.description}
            maxLength={INCIDENT_DESCRIPTION_MAX_LENGTH}
            onChange={(event) => {
              set("description", event.target.value);
            }}
          />
        )}
      </FormField>
      <FormField label="Affected service" error={errors.affectedService}>
        {(props) => (
          <input
            {...props}
            type="text"
            value={values.affectedService}
            maxLength={INCIDENT_SERVICE_MAX_LENGTH}
            onChange={(event) => {
              set("affectedService", event.target.value);
            }}
          />
        )}
      </FormField>
      <FormField label="Severity">
        {(props) => (
          <select
            {...props}
            value={values.severity}
            onChange={(event) => {
              const value = event.target.value;
              if (isOneOf(INCIDENT_SEVERITIES, value)) set("severity", value);
            }}
          >
            {INCIDENT_SEVERITIES.map((severity) => (
              <option key={severity} value={severity}>
                {SEVERITY_LABELS[severity]}
              </option>
            ))}
          </select>
        )}
      </FormField>
      <FormField label="Owner">
        {(props) => (
          <select
            {...props}
            value={values.ownerId}
            onChange={(event) => {
              set("ownerId", event.target.value);
            }}
          >
            <option value="">No owner</option>
            {ownerMissing && incident.owner && (
              <option value={incident.owner.id}>
                {incident.owner.username ?? incident.owner.email ?? incident.owner.id}
              </option>
            )}
            {owners.map((member) => (
              <option key={member.userId} value={member.userId}>
                {memberLabel(member)}
              </option>
            ))}
          </select>
        )}
      </FormField>
      <div className="form__actions">
        <button type="submit" className="button button--primary" disabled={action.busy}>
          {action.busy ? "Saving…" : "Save"}
        </button>
        <button type="button" className="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
