import { useState, type SubmitEvent } from "react";
import { Link, useNavigate } from "react-router";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { FormField } from "../../components/FormField.tsx";
import { errorMessage } from "../../hooks/useApiQuery.ts";
import { fieldErrorsOf } from "../../lib/api/fieldErrors.ts";
import { isOneOf } from "../../lib/api/validate.ts";
import { createTicket } from "../../services/ticketService.ts";
import {
  AFFECTED_SERVICE_MAX_LENGTH,
  TEXT_MAX_LENGTH,
  TICKET_CATEGORIES,
  TICKET_PRIORITIES,
  TITLE_MAX_LENGTH,
} from "../../types/ticket.ts";
import { CATEGORY_LABELS, PRIORITY_LABELS } from "./labels.ts";
import {
  EMPTY_NEW_TICKET,
  toCreateInput,
  validateNewTicket,
  type NewTicketErrors,
  type NewTicketValues,
} from "./ticketForm.ts";
import { useWorkspace } from "./workspace.ts";

/** POST /tickets. The caller becomes the requester. */
export function TicketCreatePage() {
  const { organizationId, isStaff } = useWorkspace();
  const navigate = useNavigate();
  const [values, setValues] = useState<NewTicketValues>(EMPTY_NEW_TICKET);
  const [errors, setErrors] = useState<NewTicketErrors>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const set = <K extends keyof NewTicketValues>(name: K, value: NewTicketValues[K]) => {
    setValues((previous) => ({ ...previous, [name]: value }));
  };

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) return;
    const found = validateNewTicket(values);
    setErrors(found);
    setSubmitError(null);
    if (Object.keys(found).length > 0) return;

    setSubmitting(true);
    createTicket(organizationId, toCreateInput(values, isStaff)).then(
      (ticket) => {
        void navigate(`/tickets/${String(ticket.number)}`);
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
    <section aria-labelledby="new-ticket-title">
      <p>
        <Link to="/tickets">← Back to tickets</Link>
      </p>
      <h2 id="new-ticket-title">New ticket</h2>
      <form className="form" noValidate onSubmit={handleSubmit}>
        {submitError && <ErrorNotice message={submitError} />}

        <FormField label="Title" error={errors.title}>
          {(props) => (
            <input
              {...props}
              type="text"
              value={values.title}
              maxLength={TITLE_MAX_LENGTH}
              required
              onChange={(event) => {
                set("title", event.target.value);
              }}
            />
          )}
        </FormField>

        <FormField
          label="Description"
          hint="What happened, what you expected, and any error messages."
          error={errors.description}
        >
          {(props) => (
            <textarea
              {...props}
              rows={8}
              value={values.description}
              maxLength={TEXT_MAX_LENGTH}
              required
              onChange={(event) => {
                set("description", event.target.value);
              }}
            />
          )}
        </FormField>

        <FormField label="Category">
          {(props) => (
            <select
              {...props}
              value={values.category}
              onChange={(event) => {
                const value = event.target.value;
                set("category", isOneOf(TICKET_CATEGORIES, value) ? value : "");
              }}
            >
              <option value="">Not sure</option>
              {TICKET_CATEGORIES.map((category) => (
                <option key={category} value={category}>
                  {CATEGORY_LABELS[category]}
                </option>
              ))}
            </select>
          )}
        </FormField>

        <FormField
          label="Affected service (optional)"
          hint="For example: VPN, Outlook, payroll system."
          error={errors.affectedService}
        >
          {(props) => (
            <input
              {...props}
              type="text"
              value={values.affectedService}
              maxLength={AFFECTED_SERVICE_MAX_LENGTH}
              onChange={(event) => {
                set("affectedService", event.target.value);
              }}
            />
          )}
        </FormField>

        {isStaff && (
          <FormField label="Priority">
            {(props) => (
              <select
                {...props}
                value={values.priority}
                onChange={(event) => {
                  const value = event.target.value;
                  if (isOneOf(TICKET_PRIORITIES, value)) set("priority", value);
                }}
              >
                {TICKET_PRIORITIES.map((priority) => (
                  <option key={priority} value={priority}>
                    {PRIORITY_LABELS[priority]}
                  </option>
                ))}
              </select>
            )}
          </FormField>
        )}

        <div className="form__actions">
          <button type="submit" className="button button--primary" disabled={submitting}>
            {submitting ? "Creating…" : "Create ticket"}
          </button>
          <Link to="/tickets">Cancel</Link>
        </div>
      </form>
    </section>
  );
}
