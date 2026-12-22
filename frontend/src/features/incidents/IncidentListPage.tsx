import { useId } from "react";
import { Link, useSearchParams } from "react-router";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { useApiQuery } from "../../hooks/useApiQuery.ts";
import { isOneOf } from "../../lib/api/validate.ts";
import { listIncidents } from "../../services/incidentService.ts";
import { INCIDENT_STATUSES, OPEN_INCIDENT_STATUSES } from "../../types/incident.ts";
import { formatDateTime, userLabel } from "../tickets/labels.ts";
import { useWorkspace } from "../tickets/workspace.ts";
import { useRealtimeEvent } from "../realtime/realtimeContext.ts";
import { IncidentStatusBadge, SeverityBadge } from "./IncidentBadges.tsx";
import { INCIDENT_STATUS_LABELS, incidentName } from "./labels.ts";

const PAGE_SIZE = 20;
/** "open" (default) = every status but RESOLVED; "all" = no filter. */
const VIEWS = ["open", "all", ...INCIDENT_STATUSES] as const;
type View = (typeof VIEWS)[number];

const VIEW_LABELS: Record<View, string> = {
  open: "Open incidents",
  all: "All incidents",
  ...INCIDENT_STATUS_LABELS,
};

function statusesOf(view: View) {
  if (view === "open") return OPEN_INCIDENT_STATUSES;
  if (view === "all") return [];
  return [view];
}

function pageOf(value: string | null): number {
  return value !== null && /^[1-9]\d{0,5}$/.test(value) ? Number(value) : 1;
}

/** GET /incidents (staff), status view and page in the URL. */
export function IncidentListPage() {
  const { organizationId } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const viewParam = params.get("view");
  const view: View = isOneOf(VIEWS, viewParam) ? viewParam : "open";
  const page = pageOf(params.get("page"));
  const selectId = useId();

  const key = `${organizationId}/incidents?${view}&${String(page)}`;
  const { state, reload } = useApiQuery(key, (signal) =>
    listIncidents(organizationId, { page, pageSize: PAGE_SIZE, status: statusesOf(view) }, signal),
  );
  useRealtimeEvent(["incident.changed"], reload);

  const go = (next: { view?: View; page?: number }) => {
    const search = new URLSearchParams();
    const nextView = next.view ?? view;
    if (nextView !== "open") search.set("view", nextView);
    const nextPage = next.page ?? 1;
    if (nextPage > 1) search.set("page", String(nextPage));
    setParams(search);
  };

  const pageCount =
    state.status === "loaded" ? Math.max(1, Math.ceil(state.data.total / state.data.pageSize)) : 1;

  return (
    <section aria-labelledby="incidents-title">
      <div className="page-heading">
        <h2 id="incidents-title">Incidents</h2>
        <Link className="button button--primary" to="/incidents/new">
          New incident
        </Link>
      </div>

      <div className="filters">
        <div className="field field--inline">
          <label htmlFor={selectId}>Show</label>
          <select
            id={selectId}
            value={view}
            onChange={(event) => {
              const value = event.target.value;
              if (isOneOf(VIEWS, value)) go({ view: value });
            }}
          >
            {VIEWS.map((choice) => (
              <option key={choice} value={choice}>
                {VIEW_LABELS[choice]}
              </option>
            ))}
          </select>
        </div>
      </div>

      {state.status === "loading" && <p role="status">Loading incidents…</p>}
      {state.status === "error" && <ErrorNotice message={state.message} onRetry={reload} />}
      {state.status === "loaded" && state.data.items.length === 0 && (
        <div className="empty-state">
          <p>{view === "open" ? "No open incidents." : "No incidents match."}</p>
        </div>
      )}
      {state.status === "loaded" && state.data.items.length > 0 && (
        <>
          <div className="table-wrap">
            <table className="data-table">
              <caption className="visually-hidden">Incidents</caption>
              <thead>
                <tr>
                  <th scope="col">Incident</th>
                  <th scope="col">Title</th>
                  <th scope="col">Severity</th>
                  <th scope="col">Status</th>
                  <th scope="col">Service</th>
                  <th scope="col">Tickets (open)</th>
                  <th scope="col">Owner</th>
                  <th scope="col">Updated</th>
                </tr>
              </thead>
              <tbody>
                {state.data.items.map((incident) => (
                  <tr key={incident.id}>
                    <td>{incidentName(incident.number)}</td>
                    <td>
                      <Link to={`/incidents/${String(incident.number)}`}>{incident.title}</Link>
                    </td>
                    <td>
                      <SeverityBadge severity={incident.severity} />
                    </td>
                    <td>
                      <IncidentStatusBadge status={incident.status} />
                    </td>
                    <td>{incident.affectedService ?? "—"}</td>
                    <td>
                      {incident.linkedTicketCount} ({incident.openTicketCount})
                    </td>
                    <td>{incident.owner ? userLabel(incident.owner) : "No owner"}</td>
                    <td>{formatDateTime(incident.updatedAt)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <nav className="pagination" aria-label="Pages">
            <button
              type="button"
              className="button button--small"
              disabled={page <= 1}
              onClick={() => {
                go({ page: page - 1 });
              }}
            >
              Previous
            </button>
            <span>
              Page {page} of {pageCount}
            </span>
            <button
              type="button"
              className="button button--small"
              disabled={page >= pageCount}
              onClick={() => {
                go({ page: page + 1 });
              }}
            >
              Next
            </button>
          </nav>
        </>
      )}
    </section>
  );
}
