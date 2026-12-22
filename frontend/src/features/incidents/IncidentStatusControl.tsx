import { useId, useState } from "react";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { useAction } from "../../hooks/useAction.ts";
import { isOneOf } from "../../lib/api/validate.ts";
import { updateIncident } from "../../services/incidentService.ts";
import {
  INCIDENT_STATUSES,
  type Incident,
  type IncidentStatus,
  type IncidentUpdate,
} from "../../types/incident.ts";
import { useWorkspace } from "../tickets/workspace.ts";
import { INCIDENT_STATUS_LABELS } from "./labels.ts";

function ticketsText(count: number): string {
  return count === 1 ? "1 open linked ticket" : `${String(count)} open linked tickets`;
}

/**
 * Moves the incident to another status. Resolving can also resolve the open
 * linked tickets (each through the normal ticket rules), after a confirmation.
 */
export function IncidentStatusControl({
  incident,
  onUpdated,
}: {
  incident: Incident;
  onUpdated: (result: IncidentUpdate) => void;
}) {
  const { organizationId } = useWorkspace();
  const selectId = useId();
  const others = INCIDENT_STATUSES.filter((status) => status !== incident.status);
  const [target, setTarget] = useState<IncidentStatus>(others[0] ?? "RESOLVED");
  const [confirming, setConfirming] = useState(false);
  const [resolveTickets, setResolveTickets] = useState(false);
  const action = useAction();

  const send = () => {
    const withTickets = target === "RESOLVED" && resolveTickets;
    action.run(
      () =>
        updateIncident(organizationId, incident.number, {
          status: target,
          ...(withTickets ? { resolveLinkedTickets: true } : {}),
        }),
      (result) => {
        setConfirming(false);
        setResolveTickets(false);
        onUpdated(result);
      },
    );
  };

  return (
    <div className="incident-status">
      {action.message && <ErrorNotice message={action.message} />}
      {confirming ? (
        <div className="notice notice--warn" role="alertdialog" aria-label="Confirm resolving">
          <p>Resolve {incident.title}?</p>
          {incident.openTicketCount > 0 && (
            <label className="checkbox">
              <input
                type="checkbox"
                checked={resolveTickets}
                onChange={(event) => {
                  setResolveTickets(event.target.checked);
                }}
              />{" "}
              Also resolve {ticketsText(incident.openTicketCount)}
            </label>
          )}
          <div className="button-row">
            <button
              type="button"
              className="button button--primary"
              disabled={action.busy}
              onClick={send}
            >
              {action.busy ? "Resolving…" : "Resolve incident"}
            </button>
            <button
              type="button"
              className="button"
              onClick={() => {
                setConfirming(false);
              }}
            >
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <div className="filters">
          <div className="field field--inline">
            <label htmlFor={selectId}>Move to</label>
            <select
              id={selectId}
              value={target}
              onChange={(event) => {
                const value = event.target.value;
                if (isOneOf(INCIDENT_STATUSES, value)) setTarget(value);
              }}
            >
              {others.map((status) => (
                <option key={status} value={status}>
                  {INCIDENT_STATUS_LABELS[status]}
                </option>
              ))}
            </select>
          </div>
          <button
            type="button"
            className="button button--small"
            disabled={action.busy}
            onClick={() => {
              if (target === "RESOLVED") setConfirming(true);
              else send();
            }}
          >
            Change status
          </button>
        </div>
      )}
    </div>
  );
}
