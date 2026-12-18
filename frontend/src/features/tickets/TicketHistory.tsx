import { useState } from "react";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { useApiQuery } from "../../hooks/useApiQuery.ts";
import { MAX_PAGE_SIZE, collectPages } from "../../lib/api/pages.ts";
import { getTicketHistory } from "../../services/ticketService.ts";
import type { Ticket } from "../../types/ticket.ts";
import { describeEvent, type NameLookup } from "./history.ts";
import { formatDateTime, userLabel } from "./labels.ts";
import { useWorkspace } from "./workspace.ts";

const MAX_HISTORY_PAGES = 10;

/**
 * Who changed what and when (GET /tickets/{number}/history). Loaded when first
 * opened, and again after each change to the ticket (its updatedAt is part of
 * the key).
 */
export function TicketHistory({ ticket, nameOf }: { ticket: Ticket; nameOf: NameLookup }) {
  const { organizationId } = useWorkspace();
  const [open, setOpen] = useState(false);
  const key = open
    ? `${organizationId}/tickets/${String(ticket.number)}/history@${ticket.updatedAt}`
    : null;
  const history = useApiQuery(key, (signal) =>
    collectPages(
      (page) => getTicketHistory(organizationId, ticket.number, page, MAX_PAGE_SIZE, signal),
      MAX_HISTORY_PAGES,
    ),
  );
  const { state } = history;

  return (
    <details
      className="panel"
      onToggle={(event) => {
        setOpen(event.currentTarget.open);
      }}
    >
      <summary>
        <h3 className="summary-heading">History</h3>
      </summary>
      {open && state.status === "loading" && <p role="status">Loading history…</p>}
      {open && state.status === "error" && (
        <ErrorNotice message={state.message} onRetry={history.reload} />
      )}
      {open && state.status === "loaded" && (
        <ol className="history-list">
          {state.data.items.map((event) => (
            <li key={event.id}>
              <time dateTime={event.createdAt}>{formatDateTime(event.createdAt)}</time>{" "}
              <strong>{event.actor ? userLabel(event.actor) : "Someone"}</strong>{" "}
              {describeEvent(event, nameOf).join("; ")}
            </li>
          ))}
        </ol>
      )}
    </details>
  );
}
