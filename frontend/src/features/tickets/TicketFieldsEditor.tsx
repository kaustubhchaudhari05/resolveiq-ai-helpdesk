import { useState, type SubmitEvent } from "react";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { FormField } from "../../components/FormField.tsx";
import { useAction } from "../../hooks/useAction.ts";
import type { QueryState } from "../../hooks/useApiQuery.ts";
import { fieldErrorsOf } from "../../lib/api/fieldErrors.ts";
import { isOneOf } from "../../lib/api/validate.ts";
import { updateTicket } from "../../services/ticketService.ts";
import {
  AFFECTED_SERVICE_MAX_LENGTH,
  TICKET_CATEGORIES,
  TICKET_PRIORITIES,
  type Member,
  type Ticket,
  type TicketCategory,
  type TicketChanges,
  type TicketPriority,
} from "../../types/ticket.ts";
import { CATEGORY_LABELS, PRIORITY_LABELS, userLabel } from "./labels.ts";
import { checkText } from "./ticketForm.ts";
import { isStaffRole, useWorkspace } from "./workspace.ts";

interface FieldValues {
  priority: TicketPriority;
  category: TicketCategory | "";
  affectedService: string;
  /** "" = unassigned. */
  assigneeId: string;
}

function valuesOf(ticket: Ticket): FieldValues {
  return {
    priority: ticket.priority,
    category: ticket.category ?? "",
    affectedService: ticket.affectedService ?? "",
    assigneeId: ticket.assignee?.id ?? "",
  };
}

/** Only what differs from the ticket, so the PATCH and the audit log stay minimal. */
export function fieldChanges(ticket: Ticket, values: FieldValues): TicketChanges {
  const changes: TicketChanges = {};
  if (values.priority !== ticket.priority) changes.priority = values.priority;
  const category = values.category === "" ? null : values.category;
  if (category !== ticket.category) changes.category = category;
  const service = values.affectedService.trim() === "" ? null : values.affectedService.trim();
  if (service !== ticket.affectedService) changes.affectedService = service;
  const assigneeId = values.assigneeId === "" ? null : values.assigneeId;
  if (assigneeId !== (ticket.assignee?.id ?? null)) changes.assigneeId = assigneeId;
  return changes;
}

interface AssigneeOption {
  id: string;
  label: string;
}

/** Staff who can be assigned, plus the current assignee even if no longer staff. */
function assigneeOptions(ticket: Ticket, members: Member[]): AssigneeOption[] {
  const options = members
    .filter((member) => isStaffRole(member.role))
    .map((member) => ({
      id: member.userId,
      label: member.username ?? member.email ?? member.userId,
    }))
    .sort((a, b) => a.label.localeCompare(b.label));
  const current = ticket.assignee;
  if (current && !options.some((option) => option.id === current.id)) {
    options.unshift({ id: current.id, label: userLabel(current) });
  }
  return options;
}

/** Staff-only edits: priority, category, affected service and assignee in one PATCH. */
export function TicketFieldsEditor({
  ticket,
  members,
  onUpdated,
}: {
  ticket: Ticket;
  members: QueryState<Member[]>;
  onUpdated: (ticket: Ticket) => void;
}) {
  const { organizationId } = useWorkspace();
  const [values, setValues] = useState<FieldValues>(() => valuesOf(ticket));
  const action = useAction();
  const changes = fieldChanges(ticket, values);
  const serviceError =
    checkText("Affected service", values.affectedService, AFFECTED_SERVICE_MAX_LENGTH, false) ??
    fieldErrorsOf(action.error).affectedService;
  const unchanged = Object.keys(changes).length === 0;

  const set = <K extends keyof FieldValues>(name: K, value: FieldValues[K]) => {
    action.reset();
    setValues((previous) => ({ ...previous, [name]: value }));
  };

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (unchanged || serviceError) return;
    action.run(() => updateTicket(organizationId, ticket.number, changes), onUpdated);
  };

  const options = assigneeOptions(ticket, members.status === "loaded" ? members.data : []);

  return (
    <form className="form form--compact" aria-label="Ticket details" onSubmit={handleSubmit}>
      <h3>Details</h3>
      <div className="form__grid">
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
              <option value="">Not set</option>
              {TICKET_CATEGORIES.map((category) => (
                <option key={category} value={category}>
                  {CATEGORY_LABELS[category]}
                </option>
              ))}
            </select>
          )}
        </FormField>
        <FormField label="Affected service" error={serviceError}>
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
        <FormField
          label="Assignee"
          {...(members.status === "error"
            ? { hint: "The staff list could not be loaded." }
            : {})}
        >
          {(props) => (
            <select
              {...props}
              value={values.assigneeId}
              disabled={members.status === "loading"}
              onChange={(event) => {
                set("assigneeId", event.target.value);
              }}
            >
              <option value="">Unassigned</option>
              {options.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.label}
                </option>
              ))}
            </select>
          )}
        </FormField>
      </div>
      {action.message && <ErrorNotice message={action.message} />}
      <div className="form__actions">
        <button
          type="submit"
          className="button button--primary"
          disabled={unchanged || Boolean(serviceError) || action.busy}
        >
          {action.busy ? "Saving…" : "Save details"}
        </button>
        {!unchanged && (
          <button
            type="button"
            className="button"
            onClick={() => {
              action.reset();
              setValues(valuesOf(ticket));
            }}
          >
            Undo changes
          </button>
        )}
      </div>
    </form>
  );
}
