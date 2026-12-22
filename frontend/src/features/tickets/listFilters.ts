import { isOneOf } from "../../lib/api/validate.ts";
import {
  SLA_FILTERS,
  TICKET_CATEGORIES,
  TICKET_PRIORITIES,
  TICKET_SORTS,
  TICKET_STATUSES,
  type SlaFilter,
  type TicketCategory,
  type TicketListQuery,
  type TicketPriority,
  type TicketSort,
  type TicketStatus,
} from "../../types/ticket.ts";

export const TICKET_PAGE_SIZE = 20;
export const DEFAULT_SORT: TicketSort = "-createdAt";
export const ASSIGNEE_FILTERS = ["me", "none"] as const;
export type AssigneeFilter = (typeof ASSIGNEE_FILTERS)[number];
/** Highest page the backend accepts. */
const MAX_PAGE = 10_000;

/** The ticket list filters as kept in the page URL (?status=OPEN&page=2…). */
export interface ListFilters {
  status: TicketStatus | null;
  priority: TicketPriority | null;
  category: TicketCategory | null;
  assignee: AssigneeFilter | null;
  sla: SlaFilter | null;
  sort: TicketSort;
  page: number;
}

export const NO_FILTERS: ListFilters = {
  status: null,
  priority: null,
  category: null,
  assignee: null,
  sla: null,
  sort: DEFAULT_SORT,
  page: 1,
};

function pick<T extends string>(values: readonly T[], value: string | null): T | null {
  return isOneOf(values, value) ? value : null;
}

/** Reads filters from the URL; unknown or malformed values are ignored. */
export function parseListFilters(params: URLSearchParams): ListFilters {
  const page = Number(params.get("page"));
  return {
    status: pick(TICKET_STATUSES, params.get("status")),
    priority: pick(TICKET_PRIORITIES, params.get("priority")),
    category: pick(TICKET_CATEGORIES, params.get("category")),
    assignee: pick(ASSIGNEE_FILTERS, params.get("assignee")),
    sla: pick(SLA_FILTERS, params.get("sla")),
    sort: pick(TICKET_SORTS, params.get("sort")) ?? DEFAULT_SORT,
    page: Number.isInteger(page) && page >= 1 && page <= MAX_PAGE ? page : 1,
  };
}

/** Writes filters to the URL, leaving out defaults so plain /tickets stays plain. */
export function listFiltersToParams(filters: ListFilters): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.status) params.set("status", filters.status);
  if (filters.priority) params.set("priority", filters.priority);
  if (filters.category) params.set("category", filters.category);
  if (filters.assignee) params.set("assignee", filters.assignee);
  if (filters.sla) params.set("sla", filters.sla);
  if (filters.sort !== DEFAULT_SORT) params.set("sort", filters.sort);
  if (filters.page !== 1) params.set("page", String(filters.page));
  return params;
}

export function hasActiveFilters(filters: ListFilters): boolean {
  return (
    filters.status !== null ||
    filters.priority !== null ||
    filters.category !== null ||
    filters.assignee !== null ||
    filters.sla !== null
  );
}

export function toTicketQuery(filters: ListFilters): TicketListQuery {
  const query: TicketListQuery = {
    page: filters.page,
    pageSize: TICKET_PAGE_SIZE,
    sort: filters.sort,
  };
  if (filters.status) query.status = [filters.status];
  if (filters.priority) query.priority = [filters.priority];
  if (filters.category) query.category = [filters.category];
  if (filters.assignee) query.assignee = filters.assignee;
  if (filters.sla) query.sla = filters.sla;
  return query;
}
