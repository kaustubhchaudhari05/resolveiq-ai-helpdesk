import { useId } from "react";
import { Link, useSearchParams } from "react-router";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { useApiQuery } from "../../hooks/useApiQuery.ts";
import { useNow } from "../../hooks/useNow.ts";
import { isOneOf } from "../../lib/api/validate.ts";
import { listTickets, ticketListParams } from "../../services/ticketService.ts";
import {
  SLA_FILTERS,
  TICKET_CATEGORIES,
  TICKET_PRIORITIES,
  TICKET_SORTS,
  TICKET_STATUSES,
  type TicketSummary,
} from "../../types/ticket.ts";
import {
  CATEGORY_LABELS,
  PRIORITY_LABELS,
  SORT_LABELS,
  STATUS_LABELS,
  formatDateTime,
  userLabel,
} from "./labels.ts";
import {
  ASSIGNEE_FILTERS,
  DEFAULT_SORT,
  NO_FILTERS,
  hasActiveFilters,
  listFiltersToParams,
  parseListFilters,
  toTicketQuery,
  type AssigneeFilter,
  type ListFilters,
} from "./listFilters.ts";
import { SLA_FILTER_LABELS, slaFlag } from "./sla.ts";
import { PriorityBadge, SlaBadge, StatusBadge } from "./TicketBadges.tsx";
import { useWorkspace } from "./workspace.ts";
import { useRealtimeEvent } from "../realtime/realtimeContext.ts";

const ASSIGNEE_LABELS: Record<AssigneeFilter, string> = {
  me: "Assigned to me",
  none: "Unassigned",
};

function FilterSelect<T extends string>({
  label,
  value,
  values,
  labels,
  anyLabel,
  onChange,
}: {
  label: string;
  value: T | null;
  values: readonly T[];
  labels: Record<T, string>;
  /** Text of the "no filter" option; leave out when a value is required. */
  anyLabel?: string;
  onChange: (value: T | null) => void;
}) {
  const id = useId();
  return (
    <div className="field field--inline">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        value={value ?? ""}
        onChange={(event) => {
          const selected = event.target.value;
          onChange(isOneOf(values, selected) ? selected : null);
        }}
      >
        {anyLabel !== undefined && <option value="">{anyLabel}</option>}
        {values.map((choice) => (
          <option key={choice} value={choice}>
            {labels[choice]}
          </option>
        ))}
      </select>
    </div>
  );
}

function SlaCell({ ticket, now }: { ticket: TicketSummary; now: number }) {
  const flag = slaFlag(ticket, now);
  return <td>{flag ? <SlaBadge flag={flag} /> : "—"}</td>;
}

function TicketTable({ tickets, isStaff }: { tickets: TicketSummary[]; isStaff: boolean }) {
  const now = useNow();
  return (
    <div className="table-wrap">
      <table className="data-table">
        <caption className="visually-hidden">Tickets</caption>
        <thead>
          <tr>
            <th scope="col">#</th>
            <th scope="col">Title</th>
            <th scope="col">Status</th>
            <th scope="col">Priority</th>
            <th scope="col">SLA</th>
            <th scope="col">Category</th>
            {isStaff && <th scope="col">Requester</th>}
            <th scope="col">Assignee</th>
            <th scope="col">Updated</th>
          </tr>
        </thead>
        <tbody>
          {tickets.map((ticket) => (
            <tr key={ticket.id}>
              <td>{ticket.number}</td>
              <td>
                <Link to={`/tickets/${String(ticket.number)}`}>{ticket.title}</Link>
              </td>
              <td>
                <StatusBadge status={ticket.status} />
              </td>
              <td>
                <PriorityBadge priority={ticket.priority} />
              </td>
              <SlaCell ticket={ticket} now={now} />
              <td>{ticket.category ? CATEGORY_LABELS[ticket.category] : "—"}</td>
              {isStaff && <td>{userLabel(ticket.requester)}</td>}
              <td>{userLabel(ticket.assignee)}</td>
              <td>{formatDateTime(ticket.updatedAt)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** GET /tickets with filters, sorting and paging kept in the URL. */
export function TicketListPage() {
  const { organizationId, isStaff } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const filters = parseListFilters(params);
  const query = toTicketQuery(filters);
  const key = `${organizationId}?${ticketListParams(query).toString()}`;
  const { state, reload } = useApiQuery(key, (signal) =>
    listTickets(organizationId, query, signal),
  );
  useRealtimeEvent(["ticket.changed"], reload);

  const update = (changes: Partial<ListFilters>) => {
    // Any change except paging starts again at page 1.
    const next = { ...filters, page: 1, ...changes };
    setParams(listFiltersToParams(next));
  };

  const pageCount =
    state.status === "loaded" ? Math.max(1, Math.ceil(state.data.total / state.data.pageSize)) : 1;

  return (
    <section aria-labelledby="tickets-title">
      <div className="page-heading">
        <h2 id="tickets-title">{isStaff ? "Tickets" : "My tickets"}</h2>
        <Link className="button button--primary" to="/tickets/new">
          New ticket
        </Link>
      </div>

      <form
        className="filters"
        aria-label="Filter tickets"
        onSubmit={(event) => {
          event.preventDefault();
        }}
      >
        <FilterSelect
          label="Status"
          value={filters.status}
          values={TICKET_STATUSES}
          labels={STATUS_LABELS}
          anyLabel="Any status"
          onChange={(status) => {
            update({ status });
          }}
        />
        <FilterSelect
          label="Priority"
          value={filters.priority}
          values={TICKET_PRIORITIES}
          labels={PRIORITY_LABELS}
          anyLabel="Any priority"
          onChange={(priority) => {
            update({ priority });
          }}
        />
        <FilterSelect
          label="Category"
          value={filters.category}
          values={TICKET_CATEGORIES}
          labels={CATEGORY_LABELS}
          anyLabel="Any category"
          onChange={(category) => {
            update({ category });
          }}
        />
        {isStaff && (
          <FilterSelect
            label="Assignee"
            value={filters.assignee}
            values={ASSIGNEE_FILTERS}
            labels={ASSIGNEE_LABELS}
            anyLabel="Anyone"
            onChange={(assignee) => {
              update({ assignee });
            }}
          />
        )}
        <FilterSelect
          label="SLA"
          value={filters.sla}
          values={SLA_FILTERS}
          labels={SLA_FILTER_LABELS}
          anyLabel="Any SLA state"
          onChange={(sla) => {
            update({ sla });
          }}
        />
        <FilterSelect
          label="Sort"
          value={filters.sort}
          values={TICKET_SORTS}
          labels={SORT_LABELS}
          onChange={(sort) => {
            update({ sort: sort ?? DEFAULT_SORT });
          }}
        />
        {hasActiveFilters(filters) && (
          <button
            type="button"
            className="button button--small"
            onClick={() => {
              update(NO_FILTERS);
            }}
          >
            Clear filters
          </button>
        )}
      </form>

      {state.status === "loading" && <p role="status">Loading tickets…</p>}
      {state.status === "error" && <ErrorNotice message={state.message} onRetry={reload} />}
      {state.status === "loaded" && state.data.items.length === 0 && (
        <div className="empty-state">
          {hasActiveFilters(filters) || filters.page > 1 ? (
            <p>No tickets match these filters.</p>
          ) : (
            <p>
              No tickets yet. <Link to="/tickets/new">Create the first one</Link>.
            </p>
          )}
        </div>
      )}
      {state.status === "loaded" && state.data.items.length > 0 && (
        <>
          <TicketTable tickets={state.data.items} isStaff={isStaff} />
          <nav className="pagination" aria-label="Pages">
            <button
              type="button"
              className="button button--small"
              disabled={filters.page <= 1}
              onClick={() => {
                update({ page: filters.page - 1 });
              }}
            >
              Previous
            </button>
            <span>
              Page {filters.page} of {pageCount} ({state.data.total}{" "}
              {state.data.total === 1 ? "ticket" : "tickets"})
            </span>
            <button
              type="button"
              className="button button--small"
              disabled={filters.page >= pageCount}
              onClick={() => {
                update({ page: filters.page + 1 });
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
