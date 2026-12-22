import { apiRequest, type RequestOptions } from "../lib/api/client.ts";
import {
  invalidResponse,
  isArrayOf,
  isNullableString,
  isOneOf,
  isPageOf,
  isRecord,
} from "../lib/api/validate.ts";
import {
  INCIDENT_SEVERITIES,
  INCIDENT_STATUSES,
  type CreateIncidentInput,
  type Incident,
  type IncidentChanges,
  type IncidentStatus,
  type IncidentSummary,
  type IncidentUpdate,
} from "../types/incident.ts";
import type { Page, TicketSummary } from "../types/ticket.ts";
import { isTicketSummary, isUserRef } from "./ticketService.ts";

function isIncidentSummary(value: unknown): value is IncidentSummary {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    typeof value.number === "number" &&
    typeof value.title === "string" &&
    isNullableString(value.affectedService) &&
    isOneOf(INCIDENT_SEVERITIES, value.severity) &&
    isOneOf(INCIDENT_STATUSES, value.status) &&
    (value.owner === null || isUserRef(value.owner)) &&
    (value.createdBy === null || isUserRef(value.createdBy)) &&
    typeof value.createdAt === "string" &&
    typeof value.updatedAt === "string" &&
    isNullableString(value.resolvedAt) &&
    typeof value.linkedTicketCount === "number" &&
    typeof value.openTicketCount === "number"
  );
}

export function isIncident(value: unknown): value is Incident {
  return (
    isIncidentSummary(value) && "description" in value && typeof value.description === "string"
  );
}

function isIncidentUpdate(value: unknown): value is IncidentUpdate {
  return (
    isIncident(value) &&
    "resolvedTicketNumbers" in value &&
    isArrayOf(value.resolvedTicketNumbers, (item) => typeof item === "number")
  );
}

function isIncidentPage(value: unknown): value is Page<IncidentSummary> {
  return isPageOf(value, isIncidentSummary);
}

function isTicketPage(value: unknown): value is Page<TicketSummary> {
  return isPageOf(value, isTicketSummary);
}

function isSuggestions(value: unknown): value is { items: TicketSummary[] } {
  return isRecord(value) && isArrayOf(value.items, isTicketSummary);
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

const incidentPath = (number: number) => `/incidents/${String(number)}`;

export function listIncidents(
  organizationId: string,
  query: { page: number; pageSize: number; status?: readonly IncidentStatus[] },
  signal?: AbortSignal,
): Promise<Page<IncidentSummary>> {
  const params = new URLSearchParams({
    page: String(query.page),
    pageSize: String(query.pageSize),
  });
  for (const status of query.status ?? []) params.append("status", status);
  return fetchChecked(
    `/incidents?${params.toString()}`,
    options(organizationId, signal),
    isIncidentPage,
  );
}

export function getIncident(
  organizationId: string,
  number: number,
  signal?: AbortSignal,
): Promise<Incident> {
  return fetchChecked(incidentPath(number), options(organizationId, signal), isIncident);
}

export function createIncident(
  organizationId: string,
  input: CreateIncidentInput,
): Promise<Incident> {
  return fetchChecked("/incidents", { organizationId, method: "POST", body: input }, isIncident);
}

export function updateIncident(
  organizationId: string,
  number: number,
  changes: IncidentChanges,
): Promise<IncidentUpdate> {
  return fetchChecked(
    incidentPath(number),
    { organizationId, method: "PATCH", body: changes },
    isIncidentUpdate,
  );
}

export function listLinkedTickets(
  organizationId: string,
  number: number,
  page: number,
  pageSize: number,
  signal?: AbortSignal,
): Promise<Page<TicketSummary>> {
  const params = new URLSearchParams({ page: String(page), pageSize: String(pageSize) });
  return fetchChecked(
    `${incidentPath(number)}/tickets?${params.toString()}`,
    options(organizationId, signal),
    isTicketPage,
  );
}

/** Links tickets (all or nothing); returns the incident with new counts. */
export function linkTickets(
  organizationId: string,
  number: number,
  ticketNumbers: readonly number[],
): Promise<Incident> {
  return fetchChecked(
    `${incidentPath(number)}/tickets`,
    { organizationId, method: "POST", body: { ticketNumbers } },
    isIncident,
  );
}

export async function unlinkTicket(
  organizationId: string,
  number: number,
  ticketNumber: number,
): Promise<void> {
  await apiRequest<unknown>(`${incidentPath(number)}/tickets/${String(ticketNumber)}`, {
    organizationId,
    method: "DELETE",
  });
}

export async function getSuggestedTickets(
  organizationId: string,
  number: number,
  signal?: AbortSignal,
): Promise<TicketSummary[]> {
  const data = await fetchChecked(
    `${incidentPath(number)}/suggested-tickets`,
    options(organizationId, signal),
    isSuggestions,
  );
  return data.items;
}
