import { useState } from "react";
import { Link, useParams } from "react-router";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { isNotFound, useApiQuery } from "../../hooks/useApiQuery.ts";
import { listAllMembers } from "../../services/memberService.ts";
import { getIncident } from "../../services/incidentService.ts";
import type { Incident, IncidentUpdate } from "../../types/incident.ts";
import { formatDateTime, userLabel } from "../tickets/labels.ts";
import { parseTicketNumber } from "../tickets/TicketDetailPage.tsx";
import { useWorkspace } from "../tickets/workspace.ts";
import { useRealtimeEvent } from "../realtime/realtimeContext.ts";
import { IncidentStatusBadge, SeverityBadge } from "./IncidentBadges.tsx";
import { IncidentEditor } from "./IncidentEditor.tsx";
import { IncidentStatusControl } from "./IncidentStatusControl.tsx";
import { IncidentTickets } from "./IncidentTickets.tsx";
import { incidentName } from "./labels.ts";

function NotFound() {
  return (
    <section aria-labelledby="not-found-title">
      <h2 id="not-found-title">Incident not found</h2>
      <p>It does not exist in this organization.</p>
      <p>
        <Link to="/incidents">Back to incidents</Link>
      </p>
    </section>
  );
}

function resolvedNote(result: IncidentUpdate): string | null {
  const numbers = result.resolvedTicketNumbers;
  if (numbers.length === 0) return null;
  const list = numbers.map((number) => `#${String(number)}`).join(", ");
  return numbers.length === 1 ? `Resolved ticket ${list}.` : `Resolved tickets ${list}.`;
}

function IncidentView({
  incident,
  refreshing,
  onChanged,
  onReload,
}: {
  incident: Incident;
  refreshing: boolean;
  onChanged: (incident: Incident) => void;
  onReload: () => void;
}) {
  const { organizationId } = useWorkspace();
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const members = useApiQuery(`${organizationId}/members`, (signal) =>
    listAllMembers(organizationId, signal),
  );

  const handleStatus = (result: IncidentUpdate) => {
    setNote(resolvedNote(result));
    onChanged(result);
  };

  return (
    <article aria-labelledby="incident-title" aria-busy={refreshing}>
      <p>
        <Link to="/incidents">← Back to incidents</Link>
      </p>
      {editing && members.state.status === "loaded" ? (
        <IncidentEditor
          incident={incident}
          members={members.state.data}
          onSaved={(updated) => {
            setEditing(false);
            onChanged(updated);
          }}
          onCancel={() => {
            setEditing(false);
          }}
        />
      ) : (
        <>
          <div className="page-heading">
            <h2 id="incident-title">
              <span className="muted">{incidentName(incident.number)}</span> {incident.title}
            </h2>
            <button
              type="button"
              className="button button--small"
              disabled={members.state.status !== "loaded"}
              onClick={() => {
                setNote(null);
                setEditing(true);
              }}
            >
              Edit
            </button>
          </div>
          <p className="prewrap ticket-description">{incident.description}</p>
        </>
      )}
      {members.state.status === "error" && (
        <ErrorNotice message={members.state.message} onRetry={members.reload} />
      )}

      <dl className="ticket-meta">
        <div>
          <dt>Status</dt>
          <dd>
            <IncidentStatusBadge status={incident.status} />
          </dd>
        </div>
        <div>
          <dt>Severity</dt>
          <dd>
            <SeverityBadge severity={incident.severity} />
          </dd>
        </div>
        <div>
          <dt>Affected service</dt>
          <dd>{incident.affectedService ?? "Not set"}</dd>
        </div>
        <div>
          <dt>Owner</dt>
          <dd>{incident.owner ? userLabel(incident.owner) : "No owner"}</dd>
        </div>
        <div>
          <dt>Created by</dt>
          <dd>{incident.createdBy ? userLabel(incident.createdBy) : "Unknown"}</dd>
        </div>
        <div>
          <dt>Created</dt>
          <dd>{formatDateTime(incident.createdAt)}</dd>
        </div>
        <div>
          <dt>Updated</dt>
          <dd>{formatDateTime(incident.updatedAt)}</dd>
        </div>
        {incident.resolvedAt && (
          <div>
            <dt>Resolved</dt>
            <dd>{formatDateTime(incident.resolvedAt)}</dd>
          </div>
        )}
      </dl>

      {note && (
        <p className="incident-resolved-note" role="status">
          {note}
        </p>
      )}
      <IncidentStatusControl key={incident.status} incident={incident} onUpdated={handleStatus} />
      <IncidentTickets incident={incident} onIncidentChanged={onChanged} onReload={onReload} />
    </article>
  );
}

/** /incidents/:number (staff). */
export function IncidentDetailPage() {
  const { organizationId } = useWorkspace();
  const number = parseTicketNumber(useParams().number);
  const incident = useApiQuery(
    number === null ? null : `${organizationId}/incidents/${String(number)}`,
    (signal) => getIncident(organizationId, number ?? 0, signal),
  );
  useRealtimeEvent(["incident.changed"], (event) => {
    if (event.type === "resync" || event.incidentNumber === number) incident.reload();
  });

  if (number === null) return <NotFound />;
  const { state } = incident;
  if (state.status === "loading") return <p role="status">Loading incident…</p>;
  if (state.status === "error") {
    if (isNotFound(state.error)) return <NotFound />;
    return <ErrorNotice message={state.message} onRetry={incident.reload} />;
  }
  return (
    <IncidentView
      incident={state.data}
      refreshing={incident.refreshing}
      onChanged={incident.replace}
      onReload={incident.reload}
    />
  );
}
