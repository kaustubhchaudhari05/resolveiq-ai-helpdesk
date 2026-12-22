import { apiRequest, type RequestOptions } from "../lib/api/client.ts";
import {
  invalidResponse,
  isArrayOf,
  isNullableString,
  isOneOf,
  isPageOf,
  isRecord,
} from "../lib/api/validate.ts";
import { INCIDENT_STATUSES } from "../types/incident.ts";
import {
  TICKET_ACTIONS,
  TICKET_CATEGORIES,
  TICKET_PRIORITIES,
  TICKET_STATUSES,
  type CreateTicketInput,
  type Page,
  type Ticket,
  type TicketChanges,
  type TicketComment,
  type TicketEvent,
  type TicketListQuery,
  type TicketIncidentRef,
  type TicketSla,
  type TicketSummary,
  type UserRef,
} from "../types/ticket.ts";

export function isUserRef(value: unknown): value is UserRef {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    isNullableString(value.username) &&
    isNullableString(value.email)
  );
}

function isIncidentRef(value: unknown): value is TicketIncidentRef {
  return (
    isRecord(value) &&
    typeof value.number === "number" &&
    typeof value.title === "string" &&
    isOneOf(INCIDENT_STATUSES, value.status)
  );
}

function isTicketSla(value: unknown): value is TicketSla {
  return (
    isRecord(value) &&
    typeof value.firstResponseDueAt === "string" &&
    typeof value.resolutionDueAt === "string" &&
    isNullableString(value.firstRespondedAt) &&
    isNullableString(value.pausedAt) &&
    typeof value.responseBreached === "boolean" &&
    typeof value.resolutionBreached === "boolean"
  );
}

export function isTicketSummary(value: unknown): value is TicketSummary {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    typeof value.number === "number" &&
    typeof value.title === "string" &&
    (value.category === null || isOneOf(TICKET_CATEGORIES, value.category)) &&
    isNullableString(value.affectedService) &&
    isOneOf(TICKET_PRIORITIES, value.priority) &&
    isOneOf(TICKET_STATUSES, value.status) &&
    isUserRef(value.requester) &&
    (value.assignee === null || isUserRef(value.assignee)) &&
    typeof value.createdAt === "string" &&
    typeof value.updatedAt === "string" &&
    isNullableString(value.resolvedAt) &&
    isNullableString(value.closedAt) &&
    isTicketSla(value.sla) &&
    (value.incident === null || isIncidentRef(value.incident))
  );
}

export function isTicket(value: unknown): value is Ticket {
  return (
    isTicketSummary(value) &&
    "description" in value &&
    typeof value.description === "string" &&
    "availableTransitions" in value &&
    isArrayOf(value.availableTransitions, (item) => isOneOf(TICKET_STATUSES, item))
  );
}

function isComment(value: unknown): value is TicketComment {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    isUserRef(value.author) &&
    typeof value.body === "string" &&
    typeof value.isInternal === "boolean" &&
    typeof value.createdAt === "string"
  );
}

function isEvent(value: unknown): value is TicketEvent {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    isOneOf(TICKET_ACTIONS, value.action) &&
    (value.actor === null || isUserRef(value.actor)) &&
    isRecord(value.changes) &&
    typeof value.createdAt === "string"
  );
}

function options(organizationId: string, signal?: AbortSignal): RequestOptions {
  return signal ? { organizationId, signal } : { organizationId };
}

async function fetchChecked<T>(
  path: string,
  request: RequestOptions,
  guard: (value: unknown) => value is T,
): Promise<T> {
  const data = await apiRequest<unknown>(path, request);
  if (!guard(data)) throw invalidResponse();
  return data;
}

/** Query string for GET /tickets; list filters repeat the parameter. */
export function ticketListParams(query: TicketListQuery): URLSearchParams {
  const params = new URLSearchParams();
  if (query.page !== undefined) params.set("page", String(query.page));
  if (query.pageSize !== undefined) params.set("pageSize", String(query.pageSize));
  for (const value of query.status ?? []) params.append("status", value);
  for (const value of query.priority ?? []) params.append("priority", value);
  for (const value of query.category ?? []) params.append("category", value);
  if (query.assignee !== undefined) params.set("assignee", query.assignee);
  if (query.requester !== undefined) params.set("requester", query.requester);
  if (query.sla !== undefined) params.set("sla", query.sla);
  if (query.sort !== undefined) params.set("sort", query.sort);
  return params;
}

function withQuery(path: string, params: URLSearchParams): string {
  const query = params.toString();
  return query === "" ? path : `${path}?${query}`;
}

function pageParams(page: number, pageSize: number): URLSearchParams {
  return new URLSearchParams({ page: String(page), pageSize: String(pageSize) });
}

function isTicketPage(value: unknown): value is Page<TicketSummary> {
  return isPageOf(value, isTicketSummary);
}

function isCommentPage(value: unknown): value is Page<TicketComment> {
  return isPageOf(value, isComment);
}

function isEventPage(value: unknown): value is Page<TicketEvent> {
  return isPageOf(value, isEvent);
}

export function listTickets(
  organizationId: string,
  query: TicketListQuery,
  signal?: AbortSignal,
): Promise<Page<TicketSummary>> {
  return fetchChecked(
    withQuery("/tickets", ticketListParams(query)),
    options(organizationId, signal),
    isTicketPage,
  );
}

export function getTicket(
  organizationId: string,
  number: number,
  signal?: AbortSignal,
): Promise<Ticket> {
  return fetchChecked(`/tickets/${String(number)}`, options(organizationId, signal), isTicket);
}

export function createTicket(organizationId: string, input: CreateTicketInput): Promise<Ticket> {
  return fetchChecked("/tickets", { organizationId, method: "POST", body: input }, isTicket);
}

export function updateTicket(
  organizationId: string,
  number: number,
  changes: TicketChanges,
): Promise<Ticket> {
  return fetchChecked(
    `/tickets/${String(number)}`,
    { organizationId, method: "PATCH", body: changes },
    isTicket,
  );
}

export function listComments(
  organizationId: string,
  number: number,
  page: number,
  pageSize: number,
  signal?: AbortSignal,
): Promise<Page<TicketComment>> {
  return fetchChecked(
    withQuery(`/tickets/${String(number)}/comments`, pageParams(page, pageSize)),
    options(organizationId, signal),
    isCommentPage,
  );
}

export function addComment(
  organizationId: string,
  number: number,
  input: { body: string; isInternal: boolean },
): Promise<TicketComment> {
  return fetchChecked(
    `/tickets/${String(number)}/comments`,
    { organizationId, method: "POST", body: input },
    isComment,
  );
}

export function getTicketHistory(
  organizationId: string,
  number: number,
  page: number,
  pageSize: number,
  signal?: AbortSignal,
): Promise<Page<TicketEvent>> {
  return fetchChecked(
    withQuery(`/tickets/${String(number)}/history`, pageParams(page, pageSize)),
    options(organizationId, signal),
    isEventPage,
  );
}
