import { ApiError, apiRequest, type RequestOptions } from "../lib/api/client.ts";
import {
  invalidResponse,
  isArrayOf,
  isNullableString,
  isOneOf,
  isRecord,
} from "../lib/api/validate.ts";
import {
  ANALYSIS_STATUSES,
  type RecommendationStep,
  type SuggestionField,
  type TicketAnalysis,
  type TicketRecommendation,
} from "../types/ai.ts";
import { ANSWER_STATUSES } from "../types/knowledge.ts";
import { TICKET_CATEGORIES, TICKET_PRIORITIES, type Ticket } from "../types/ticket.ts";
import { ASK_TIMEOUT_MS, isCitation } from "./knowledgeService.ts";
import { isTicket, isUserRef } from "./ticketService.ts";

export function isTicketAnalysis(value: unknown): value is TicketAnalysis {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    isOneOf(ANALYSIS_STATUSES, value.status) &&
    (value.category === null || isOneOf(TICKET_CATEGORIES, value.category)) &&
    isNullableString(value.affectedService) &&
    (value.priority === null || isOneOf(TICKET_PRIORITIES, value.priority)) &&
    isNullableString(value.priorityReason) &&
    isNullableString(value.summary) &&
    isNullableString(value.errorCode) &&
    isNullableString(value.provider) &&
    isNullableString(value.model) &&
    (value.durationMs === null || typeof value.durationMs === "number") &&
    (value.requestedBy === null || isUserRef(value.requestedBy)) &&
    typeof value.ticketChanged === "boolean" &&
    typeof value.createdAt === "string" &&
    isNullableString(value.startedAt) &&
    isNullableString(value.completedAt)
  );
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

function analysisPath(number: number): string {
  return `/tickets/${String(number)}/ai-analysis`;
}

/** The newest analysis, or null when the ticket has none yet. */
export async function getTicketAnalysis(
  organizationId: string,
  number: number,
  signal?: AbortSignal,
): Promise<TicketAnalysis | null> {
  const request: RequestOptions = signal ? { organizationId, signal } : { organizationId };
  try {
    return await fetchChecked(analysisPath(number), request, isTicketAnalysis);
  } catch (error) {
    if (error instanceof ApiError && error.code === "AI_ANALYSIS_NOT_FOUND") return null;
    throw error;
  }
}

/** Queues a new analysis (202); the result is PENDING. */
export function requestTicketAnalysis(
  organizationId: string,
  number: number,
): Promise<TicketAnalysis> {
  return fetchChecked(analysisPath(number), { organizationId, method: "POST" }, isTicketAnalysis);
}

/** Copies the chosen suggestions onto the ticket; returns the updated ticket. */
export function applySuggestions(
  organizationId: string,
  number: number,
  analysisId: string,
  fields: readonly SuggestionField[],
): Promise<Ticket> {
  return fetchChecked(
    `${analysisPath(number)}/${encodeURIComponent(analysisId)}/apply`,
    { organizationId, method: "POST", body: { fields } },
    isTicket,
  );
}

function isStep(value: unknown): value is RecommendationStep {
  return (
    isRecord(value) &&
    typeof value.text === "string" &&
    isArrayOf(value.citations, (item): item is number => typeof item === "number")
  );
}

function isRecommendation(value: unknown): value is TicketRecommendation {
  return (
    isRecord(value) &&
    isOneOf(ANSWER_STATUSES, value.status) &&
    isArrayOf(value.steps, isStep) &&
    isArrayOf(value.citations, isCitation) &&
    typeof value.aiGenerated === "boolean" &&
    isNullableString(value.provider) &&
    isNullableString(value.model)
  );
}

/** Troubleshooting steps from the knowledge base (synchronous, nothing stored). */
export function getRecommendations(
  organizationId: string,
  number: number,
): Promise<TicketRecommendation> {
  return fetchChecked(
    `/tickets/${String(number)}/recommendations`,
    { organizationId, method: "POST", timeoutMs: ASK_TIMEOUT_MS },
    isRecommendation,
  );
}
