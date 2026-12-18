import { useState } from "react";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { useAction } from "../../hooks/useAction.ts";
import { updateTicket } from "../../services/ticketService.ts";
import type { Ticket, TicketChanges, TicketStatus } from "../../types/ticket.ts";
import { transitionLabel } from "./labels.ts";
import { useWorkspace } from "./workspace.ts";

/**
 * Buttons for the moves the backend allows this user (availableTransitions).
 * The rules themselves stay on the server.
 */
export function TicketStatusActions({
  ticket,
  onUpdated,
}: {
  ticket: Ticket;
  onUpdated: (ticket: Ticket) => void;
}) {
  const { organizationId, userId, isStaff } = useWorkspace();
  const action = useAction();
  // Closing is final, so it asks once more.
  const [confirmingClose, setConfirmingClose] = useState(false);

  if (ticket.availableTransitions.length === 0) return null;

  // Staff starting work on an unassigned ticket take it in the same change
  // (IN_PROGRESS needs an assignee).
  const takesTicket = (target: TicketStatus) =>
    target === "IN_PROGRESS" && isStaff && ticket.assignee === null;

  const move = (target: TicketStatus) => {
    const changes: TicketChanges = { status: target };
    if (takesTicket(target)) changes.assigneeId = userId;
    action.run(
      () => updateTicket(organizationId, ticket.number, changes),
      (updated) => {
        setConfirmingClose(false);
        onUpdated(updated);
      },
    );
  };

  return (
    <div className="status-actions">
      <div className="button-row" role="group" aria-label="Change status">
        {ticket.availableTransitions.map((target) => (
          <button
            key={target}
            type="button"
            className="button"
            disabled={action.busy}
            onClick={() => {
              if (target === "CLOSED") setConfirmingClose(true);
              else move(target);
            }}
          >
            {takesTicket(target)
              ? "Assign to me and start"
              : transitionLabel(ticket.status, target, isStaff)}
          </button>
        ))}
      </div>
      {confirmingClose && (
        <div className="notice notice--warn" role="alertdialog" aria-label="Confirm closing">
          <p>A closed ticket cannot be reopened or commented on. Close it?</p>
          <div className="button-row">
            <button
              type="button"
              className="button button--primary"
              disabled={action.busy}
              onClick={() => {
                move("CLOSED");
              }}
            >
              Yes, {transitionLabel(ticket.status, "CLOSED", isStaff).toLowerCase()}
            </button>
            <button
              type="button"
              className="button"
              onClick={() => {
                setConfirmingClose(false);
              }}
            >
              Cancel
            </button>
          </div>
        </div>
      )}
      {action.message && <ErrorNotice message={action.message} />}
    </div>
  );
}
