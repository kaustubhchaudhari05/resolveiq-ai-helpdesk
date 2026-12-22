import { useState } from "react";
import { Link, useParams } from "react-router";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { isNotFound, useApiQuery, type QueryState } from "../../hooks/useApiQuery.ts";
import { useNow } from "../../hooks/useNow.ts";
import { listAllMembers } from "../../services/memberService.ts";
import { getTicket } from "../../services/ticketService.ts";
import type { Member, Ticket, TicketIncidentRef } from "../../types/ticket.ts";
import { IncidentStatusBadge } from "../incidents/IncidentBadges.tsx";
import { INCIDENT_STATUS_LABELS, incidentName } from "../incidents/labels.ts";
import type { NameLookup } from "./history.ts";
import { CATEGORY_LABELS, formatDateTime, userLabel } from "./labels.ts";
import { TicketAiPanel } from "./TicketAiPanel.tsx";
import { slaLines } from "./sla.ts";
import { PriorityBadge, StatusBadge } from "./TicketBadges.tsx";
import { TicketComments } from "./TicketComments.tsx";
import { TicketFieldsEditor } from "./TicketFieldsEditor.tsx";
import { TicketHistory } from "./TicketHistory.tsx";
import { TicketRecommendationsPanel } from "./TicketRecommendationsPanel.tsx";
import { TicketStatusActions } from "./TicketStatusActions.tsx";
import { TicketTextEditor } from "./TicketTextEditor.tsx";
import { useWorkspace, type Workspace } from "./workspace.ts";
import { useRealtimeEvent } from "../realtime/realtimeContext.ts";

/** Largest ticket number the backend accepts (PostgreSQL int). */
const MAX_TICKET_NUMBER = 2_147_483_647;

/** "42" → 42; anything else (0, "1e3", "042", too large) → null. */
export function parseTicketNumber(value: string | undefined): number | null {
  if (value === undefined || !/^[1-9]\d{0,9}$/.test(value)) return null;
  const number = Number(value);
  return number <= MAX_TICKET_NUMBER ? number : null;
}

function NotFound() {
  return (
    <section aria-labelledby="not-found-title">
      <h2 id="not-found-title">Ticket not found</h2>
      <p>It does not exist in this organization, or you do not have access to it.</p>
      <p>
        <Link to="/tickets">Back to tickets</Link>
      </p>
    </section>
  );
}

/** Staff get a link to the incident; requesters only its title and status. */
function IncidentNote({ incident, isStaff }: { incident: TicketIncidentRef; isStaff: boolean }) {
  const status = INCIDENT_STATUS_LABELS[incident.status];
  if (isStaff) {
    return (
      <p className="incident-note">
        Part of incident{" "}
        <Link to={`/incidents/${String(incident.number)}`}>
          {incidentName(incident.number)} {incident.title}
        </Link>{" "}
        <IncidentStatusBadge status={incident.status} />
      </p>
    );
  }
  return (
    <p className="incident-note">
      Part of a known issue: {incident.title} ({status.toLowerCase()})
    </p>
  );
}

function canEditText(ticket: Ticket, workspace: Workspace): boolean {
  if (ticket.status === "CLOSED") return false;
  if (workspace.isStaff) return true;
  return ticket.requester.id === workspace.userId && ticket.status === "OPEN";
}

function nameLookup(ticket: Ticket, members: QueryState<Member[]>): NameLookup {
  const names = new Map<string, string>();
  if (members.status === "loaded") {
    for (const member of members.data) {
      names.set(member.userId, member.username ?? member.email ?? member.userId);
    }
  }
  names.set(ticket.requester.id, userLabel(ticket.requester));
  if (ticket.assignee) names.set(ticket.assignee.id, userLabel(ticket.assignee));
  return (userId) => names.get(userId) ?? null;
}

function TicketView({
  ticket,
  refreshing,
  onUpdated,
  onReload,
}: {
  ticket: Ticket;
  refreshing: boolean;
  onUpdated: (ticket: Ticket) => void;
  onReload: () => void;
}) {
  const workspace = useWorkspace();
  const { organizationId, isStaff } = workspace;
  const [editingText, setEditingText] = useState(false);
  const now = useNow();
  // Only staff may list members (membership:read); employees never need it.
  const members = useApiQuery(isStaff ? `${organizationId}/members` : null, (signal) =>
    listAllMembers(organizationId, signal),
  );

  const handleUpdated = (updated: Ticket) => {
    setEditingText(false);
    onUpdated(updated);
  };

  return (
    <article aria-labelledby="ticket-title" aria-busy={refreshing}>
      <p>
        <Link to="/tickets">← Back to tickets</Link>
      </p>
      {editingText ? (
        <TicketTextEditor
          ticket={ticket}
          onUpdated={handleUpdated}
          onCancel={() => {
            setEditingText(false);
          }}
        />
      ) : (
        <>
          <div className="page-heading">
            <h2 id="ticket-title">
              <span className="muted">#{ticket.number}</span> {ticket.title}
            </h2>
            {canEditText(ticket, workspace) && (
              <button
                type="button"
                className="button button--small"
                onClick={() => {
                  setEditingText(true);
                }}
              >
                Edit
              </button>
            )}
          </div>
          <p className="prewrap ticket-description">{ticket.description}</p>
        </>
      )}

      <dl className="ticket-meta">
        <div>
          <dt>Status</dt>
          <dd>
            <StatusBadge status={ticket.status} />
          </dd>
        </div>
        <div>
          <dt>Priority</dt>
          <dd>
            <PriorityBadge priority={ticket.priority} />
          </dd>
        </div>
        <div>
          <dt>Category</dt>
          <dd>{ticket.category ? CATEGORY_LABELS[ticket.category] : "Not set"}</dd>
        </div>
        <div>
          <dt>Affected service</dt>
          <dd>{ticket.affectedService ?? "Not set"}</dd>
        </div>
        <div>
          <dt>Requester</dt>
          <dd>{userLabel(ticket.requester)}</dd>
        </div>
        <div>
          <dt>Assignee</dt>
          <dd>{userLabel(ticket.assignee)}</dd>
        </div>
        <div>
          <dt>Created</dt>
          <dd>{formatDateTime(ticket.createdAt)}</dd>
        </div>
        <div>
          <dt>Updated</dt>
          <dd>{formatDateTime(ticket.updatedAt)}</dd>
        </div>
        {ticket.resolvedAt && (
          <div>
            <dt>Resolved</dt>
            <dd>{formatDateTime(ticket.resolvedAt)}</dd>
          </div>
        )}
        {ticket.closedAt && (
          <div>
            <dt>Closed</dt>
            <dd>{formatDateTime(ticket.closedAt)}</dd>
          </div>
        )}
        {slaLines(ticket, now).map((line) => (
          <div key={line.label}>
            <dt>{line.label}</dt>
            <dd className={`sla sla--${line.tone}`}>{line.text}</dd>
          </div>
        ))}
      </dl>

      {ticket.incident && <IncidentNote incident={ticket.incident} isStaff={isStaff} />}

      <TicketStatusActions ticket={ticket} onUpdated={handleUpdated} />

      {/* Staff only, for convenience: the API enforces ai:read itself. */}
      {isStaff && <TicketAiPanel ticket={ticket} onUpdated={handleUpdated} />}
      {isStaff && <TicketRecommendationsPanel key={ticket.number} ticket={ticket} />}

      {isStaff && ticket.status !== "CLOSED" && (
        // Remount after every change so the form starts from the saved values.
        <TicketFieldsEditor
          key={ticket.updatedAt}
          ticket={ticket}
          members={members.state}
          onUpdated={handleUpdated}
        />
      )}

      <TicketComments ticket={ticket} onTicketChanged={onReload} />
      <TicketHistory ticket={ticket} nameOf={nameLookup(ticket, members.state)} />
    </article>
  );
}

/** /tickets/:number */
export function TicketDetailPage() {
  const { organizationId } = useWorkspace();
  const number = parseTicketNumber(useParams().number);
  const ticket = useApiQuery(
    number === null ? null : `${organizationId}/tickets/${String(number)}`,
    (signal) => getTicket(organizationId, number ?? 0, signal),
  );
  // A comment can change the ticket too (a requester's reply restarts work).
  useRealtimeEvent(["ticket.changed", "ticket.commented"], (event) => {
    if (event.type === "resync" || event.ticketNumber === number) ticket.reload();
  });

  if (number === null) return <NotFound />;
  const { state } = ticket;
  if (state.status === "loading") return <p role="status">Loading ticket…</p>;
  if (state.status === "error") {
    if (isNotFound(state.error)) return <NotFound />;
    return <ErrorNotice message={state.message} onRetry={ticket.reload} />;
  }
  return (
    <TicketView
      ticket={state.data}
      refreshing={ticket.refreshing}
      onUpdated={ticket.replace}
      onReload={ticket.reload}
    />
  );
}
