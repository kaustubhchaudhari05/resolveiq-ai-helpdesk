import { useState, type SubmitEvent } from "react";
import { Link, useNavigate } from "react-router";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { FormField } from "../../components/FormField.tsx";
import { errorMessage, useApiQuery } from "../../hooks/useApiQuery.ts";
import { fieldErrorsOf } from "../../lib/api/fieldErrors.ts";
import { isOneOf } from "../../lib/api/validate.ts";
import { createIncident } from "../../services/incidentService.ts";
import { listAllMembers } from "../../services/memberService.ts";
import {
  INCIDENT_DESCRIPTION_MAX_LENGTH,
  INCIDENT_SERVICE_MAX_LENGTH,
  INCIDENT_SEVERITIES,
  INCIDENT_TITLE_MAX_LENGTH,
} from "../../types/incident.ts";
import { useWorkspace } from "../tickets/workspace.ts";
import {
  EMPTY_INCIDENT,
  memberLabel,
  possibleOwners,
  toCreateIncidentInput,
  validateIncident,
  type IncidentFormErrors,
  type IncidentFormValues,
} from "./incidentForm.ts";
import { SEVERITY_LABELS } from "./labels.ts";

/** POST /incidents (staff). */
export function IncidentCreatePage() {
  const { organizationId, userId } = useWorkspace();
  const navigate = useNavigate();
  const [values, setValues] = useState<IncidentFormValues>({ ...EMPTY_INCIDENT, ownerId: userId });
  const [errors, setErrors] = useState<IncidentFormErrors>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const members = useApiQuery(`${organizationId}/members`, (signal) =>
    listAllMembers(organizationId, signal),
  );
  const owners = members.state.status === "loaded" ? possibleOwners(members.state.data) : [];

  const set = <K extends keyof IncidentFormValues>(name: K, value: IncidentFormValues[K]) => {
    setValues((previous) => ({ ...previous, [name]: value }));
  };

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) return;
    const found = validateIncident(values);
    setErrors(found);
    setSubmitError(null);
    if (Object.keys(found).length > 0) return;

    setSubmitting(true);
    createIncident(organizationId, toCreateIncidentInput(values)).then(
      (incident) => {
        void navigate(`/incidents/${String(incident.number)}`);
      },
      (error: unknown) => {
        setSubmitting(false);
        const fields = fieldErrorsOf(error);
        setErrors({
          ...(fields.title ? { title: fields.title } : {}),
          ...(fields.description ? { description: fields.description } : {}),
          ...(fields.affectedService ? { affectedService: fields.affectedService } : {}),
        });
        setSubmitError(errorMessage(error));
      },
    );
  };

  return (
    <section aria-labelledby="new-incident-title">
      <p>
        <Link to="/incidents">← Back to incidents</Link>
      </p>
      <h2 id="new-incident-title">New incident</h2>
      <form className="form" noValidate onSubmit={handleSubmit}>
        {submitError && <ErrorNotice message={submitError} />}

        <FormField label="Title" error={errors.title}>
          {(props) => (
            <input
              {...props}
              type="text"
              value={values.title}
              maxLength={INCIDENT_TITLE_MAX_LENGTH}
              required
              onChange={(event) => {
                set("title", event.target.value);
              }}
            />
          )}
        </FormField>

        <FormField
          label="Description"
          hint="Visible to staff only. Requesters see only the title and status."
          error={errors.description}
        >
          {(props) => (
            <textarea
              {...props}
              rows={6}
              value={values.description}
              maxLength={INCIDENT_DESCRIPTION_MAX_LENGTH}
              required
              onChange={(event) => {
                set("description", event.target.value);
              }}
            />
          )}
        </FormField>

        <FormField label="Affected service (optional)" error={errors.affectedService}>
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
              disabled={members.state.status !== "loaded"}
              onChange={(event) => {
                set("ownerId", event.target.value);
              }}
            >
              <option value="">No owner</option>
              {owners.map((member) => (
                <option key={member.userId} value={member.userId}>
                  {memberLabel(member)}
                </option>
              ))}
            </select>
          )}
        </FormField>

        <div className="form__actions">
          <button type="submit" className="button button--primary" disabled={submitting}>
            {submitting ? "Creating…" : "Create incident"}
          </button>
          <Link to="/incidents">Cancel</Link>
        </div>
      </form>
    </section>
  );
}
