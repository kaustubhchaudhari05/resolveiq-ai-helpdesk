import { useState, type SubmitEvent } from "react";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { FormField } from "../../components/FormField.tsx";
import { useAction } from "../../hooks/useAction.ts";
import { fieldErrorsOf } from "../../lib/api/fieldErrors.ts";
import { updateTicket } from "../../services/ticketService.ts";
import {
  TEXT_MAX_LENGTH,
  TITLE_MAX_LENGTH,
  type Ticket,
  type TicketChanges,
} from "../../types/ticket.ts";
import { checkText } from "./ticketForm.ts";
import { useWorkspace } from "./workspace.ts";

/** Edit title and description. Shown to staff, and to the requester while the ticket is OPEN. */
export function TicketTextEditor({
  ticket,
  onUpdated,
  onCancel,
}: {
  ticket: Ticket;
  onUpdated: (ticket: Ticket) => void;
  onCancel: () => void;
}) {
  const { organizationId } = useWorkspace();
  const [title, setTitle] = useState(ticket.title);
  const [description, setDescription] = useState(ticket.description);
  const [showErrors, setShowErrors] = useState(false);
  const action = useAction();
  const serverErrors = fieldErrorsOf(action.error);

  const titleError =
    (showErrors ? checkText("Title", title, TITLE_MAX_LENGTH, true) : undefined) ??
    serverErrors.title;
  const descriptionError =
    (showErrors ? checkText("Description", description, TEXT_MAX_LENGTH, true) : undefined) ??
    serverErrors.description;

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    setShowErrors(true);
    if (
      checkText("Title", title, TITLE_MAX_LENGTH, true) ||
      checkText("Description", description, TEXT_MAX_LENGTH, true)
    ) {
      return;
    }
    const changes: TicketChanges = {};
    if (title.trim() !== ticket.title) changes.title = title.trim();
    if (description.trim() !== ticket.description) changes.description = description.trim();
    if (Object.keys(changes).length === 0) {
      onCancel();
      return;
    }
    action.run(() => updateTicket(organizationId, ticket.number, changes), onUpdated);
  };

  return (
    <form className="form" aria-label="Edit ticket text" noValidate onSubmit={handleSubmit}>
      <FormField label="Title" error={titleError}>
        {(props) => (
          <input
            {...props}
            type="text"
            value={title}
            maxLength={TITLE_MAX_LENGTH}
            onChange={(event) => {
              setTitle(event.target.value);
            }}
          />
        )}
      </FormField>
      <FormField label="Description" error={descriptionError}>
        {(props) => (
          <textarea
            {...props}
            rows={8}
            value={description}
            maxLength={TEXT_MAX_LENGTH}
            onChange={(event) => {
              setDescription(event.target.value);
            }}
          />
        )}
      </FormField>
      {action.message && <ErrorNotice message={action.message} />}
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
