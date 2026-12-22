import { useId, useState, type SubmitEvent } from "react";
import { Link } from "react-router";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { useAction } from "../../hooks/useAction.ts";
import { useApiQuery } from "../../hooks/useApiQuery.ts";
import {
  getSuggestedTickets,
  linkTickets,
  listLinkedTickets,
  unlinkTicket,
} from "../../services/incidentService.ts";
import { MAX_LINK, type Incident } from "../../types/incident.ts";
import type { TicketSummary } from "../../types/ticket.ts";
import { formatDateTime, userLabel } from "../tickets/labels.ts";
import { PriorityBadge, StatusBadge } from "../tickets/TicketBadges.tsx";
import { useWorkspace } from "../tickets/workspace.ts";
import { useRealtimeEvent } from "../realtime/realtimeContext.ts";
import { parseTicketNumbers } from "./labels.ts";

/** Linked tickets shown on the page (one API page). */
const LINKED_PAGE_SIZE = 100;

function TicketLink({ ticket }: { ticket: TicketSummary }) {
  return (
    <Link to={`/tickets/${String(ticket.number)}`}>
      #{ticket.number} {ticket.title}
    </Link>
  );
}

function AddTicketsForm({
  incident,
  onLinked,
}: {
  incident: Incident;
  onLinked: (incident: Incident) => void;
}) {
  const { organizationId } = useWorkspace();
  const inputId = useId();
  const [text, setText] = useState("");
  const [inputError, setInputError] = useState<string | null>(null);
  const action = useAction();

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const numbers = parseTicketNumbers(text);
    if (numbers === null) {
      setInputError("Enter ticket numbers separated by commas, e.g. 12, 15.");
      return;
    }
    if (numbers.length > MAX_LINK) {
      setInputError(`Link at most ${String(MAX_LINK)} tickets at once.`);
      return;
    }
    setInputError(null);
    action.run(
      () => linkTickets(organizationId, incident.number, numbers),
      (updated) => {
        setText("");
        onLinked(updated);
      },
    );
  };

  return (
    <form className="filters" noValidate onSubmit={handleSubmit} aria-label="Link tickets">
      <div className="field field--inline">
        <label htmlFor={inputId}>Ticket numbers</label>
        <input
          id={inputId}
          type="text"
          value={text}
          placeholder="12, 15"
          aria-invalid={inputError !== null}
          onChange={(event) => {
            setText(event.target.value);
          }}
        />
      </div>
      <button type="submit" className="button button--small" disabled={action.busy}>
        {action.busy ? "Linking…" : "Link tickets"}
      </button>
      {inputError && (
        <p className="field__error" role="alert">
          {inputError}
        </p>
      )}
      {action.message && <ErrorNotice message={action.message} />}
    </form>
  );
}

function Suggestions({
  incident,
  version,
  onLinked,
}: {
  incident: Incident;
  /** Changes whenever the linked tickets change, to reload the suggestions. */
  version: string;
  onLinked: (incident: Incident) => void;
}) {
  const { organizationId } = useWorkspace();
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set());
  const action = useAction();
  const suggestions = useApiQuery(
    `${organizationId}/incidents/${String(incident.number)}/suggested?${version}`,
    (signal) => getSuggestedTickets(organizationId, incident.number, signal),
  );

  if (incident.affectedService === null) {
    return <p className="muted">Set an affected service to see suggested tickets.</p>;
  }
  const { state } = suggestions;
  if (state.status === "loading") return <p role="status">Looking for related tickets…</p>;
  if (state.status === "error") {
    return <ErrorNotice message={state.message} onRetry={suggestions.reload} />;
  }
  if (state.data.length === 0) {
    return <p className="muted">No open, unlinked tickets for this service around this time.</p>;
  }

  const toggle = (number: number, on: boolean) => {
    setSelected((previous) => {
      const next = new Set(previous);
      if (on) next.add(number);
      else next.delete(number);
      return next;
    });
  };

  return (
    <div>
      {action.message && <ErrorNotice message={action.message} />}
      <ul className="plain-list">
        {state.data.map((ticket) => (
          <li key={ticket.id}>
            <label className="checkbox">
              <input
                type="checkbox"
                checked={selected.has(ticket.number)}
                onChange={(event) => {
                  toggle(ticket.number, event.target.checked);
                }}
              />
              #{ticket.number} {ticket.title}{" "}
              <span className="muted">({formatDateTime(ticket.createdAt)})</span>
            </label>
          </li>
        ))}
      </ul>
      <button
        type="button"
        className="button button--small"
        disabled={selected.size === 0 || action.busy}
        onClick={() => {
          action.run(
            () => linkTickets(organizationId, incident.number, [...selected]),
            (updated) => {
              setSelected(new Set());
              onLinked(updated);
            },
          );
        }}
      >
        Link selected ({selected.size})
      </button>
    </div>
  );
}

/** Tickets linked to the incident, with unlink, link by number and suggestions. */
export function IncidentTickets({
  incident,
  onIncidentChanged,
  onReload,
}: {
  incident: Incident;
  onIncidentChanged: (incident: Incident) => void;
  /** Reloads the incident (its ticket counts change when a ticket is unlinked). */
  onReload: () => void;
}) {
  const { organizationId } = useWorkspace();
  const unlink = useAction();
  const version = `${incident.updatedAt}/${String(incident.linkedTicketCount)}`;
  const linked = useApiQuery(
    `${organizationId}/incidents/${String(incident.number)}/tickets?${version}`,
    (signal) =>
      listLinkedTickets(organizationId, incident.number, 1, LINKED_PAGE_SIZE, signal),
  );
  useRealtimeEvent(["ticket.changed"], linked.reload);
  const { state } = linked;

  return (
    <section className="panel" aria-labelledby="incident-tickets-title">
      <h3 id="incident-tickets-title">Linked tickets ({incident.linkedTicketCount})</h3>
      {unlink.message && <ErrorNotice message={unlink.message} />}
      {state.status === "loading" && <p role="status">Loading linked tickets…</p>}
      {state.status === "error" && <ErrorNotice message={state.message} onRetry={linked.reload} />}
      {state.status === "loaded" && state.data.items.length === 0 && (
        <p className="muted">No tickets linked yet.</p>
      )}
      {state.status === "loaded" && state.data.items.length > 0 && (
        <div className="table-wrap">
          <table className="data-table">
            <caption className="visually-hidden">Linked tickets</caption>
            <thead>
              <tr>
                <th scope="col">Ticket</th>
                <th scope="col">Status</th>
                <th scope="col">Priority</th>
                <th scope="col">Requester</th>
                <th scope="col">
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {state.data.items.map((ticket) => (
                <tr key={ticket.id}>
                  <td>
                    <TicketLink ticket={ticket} />
                  </td>
                  <td>
                    <StatusBadge status={ticket.status} />
                  </td>
                  <td>
                    <PriorityBadge priority={ticket.priority} />
                  </td>
                  <td>{userLabel(ticket.requester)}</td>
                  <td>
                    <button
                      type="button"
                      className="button button--small"
                      disabled={unlink.busy}
                      aria-label={`Unlink ticket #${String(ticket.number)}`}
                      onClick={() => {
                        unlink.run(
                          () => unlinkTicket(organizationId, incident.number, ticket.number),
                          () => {
                            linked.reload();
                            onReload();
                          },
                        );
                      }}
                    >
                      Unlink
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {state.data.total > state.data.items.length && (
            <p className="muted">
              Showing the newest {state.data.items.length} of {state.data.total} tickets.
            </p>
          )}
        </div>
      )}

      {incident.status !== "RESOLVED" && (
        <>
          <h4>Link tickets</h4>
          <AddTicketsForm incident={incident} onLinked={onIncidentChanged} />
          <h4>Suggested tickets</h4>
          <p className="muted">
            Open, unlinked tickets for the same service created within 48 hours of the incident.
          </p>
          <Suggestions incident={incident} version={version} onLinked={onIncidentChanged} />
        </>
      )}
    </section>
  );
}
