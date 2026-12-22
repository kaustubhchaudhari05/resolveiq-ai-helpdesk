import type { TicketAnalysis } from "../types/ai.ts";
import type {
  Member,
  Page,
  Ticket,
  TicketComment,
  TicketEvent,
  TicketSla,
  UserRef,
} from "../types/ticket.ts";

export const ORG_ID = "11111111-1111-1111-1111-111111111111";
export const ME_ID = "aaaaaaaa-0000-0000-0000-000000000001";
export const SAM_ID = "aaaaaaaa-0000-0000-0000-000000000002";
export const EMMA_ID = "aaaaaaaa-0000-0000-0000-000000000003";

export const ME: UserRef = { id: ME_ID, username: "alice.admin", email: "alice@example.test" };
export const SAM: UserRef = { id: SAM_ID, username: "sam.agent", email: "sam@example.test" };
export const EMMA: UserRef = { id: EMMA_ID, username: "emma.employee", email: "emma@example.test" };

/** Deadlines far ahead by default, so tests not about the SLA show no marker. */
export function makeSla(overrides: Partial<TicketSla> = {}): TicketSla {
  return {
    firstResponseDueAt: "2099-01-01T09:00:00Z",
    resolutionDueAt: "2099-01-04T09:00:00Z",
    firstRespondedAt: null,
    pausedAt: null,
    responseBreached: false,
    resolutionBreached: false,
    ...overrides,
  };
}

export function makeTicket(overrides: Partial<Ticket> = {}): Ticket {
  return {
    id: "tttttttt-0000-0000-0000-000000000042",
    number: 42,
    title: "VPN drops every hour",
    description: "Since Monday the VPN disconnects.\nError 809.",
    category: "NETWORK",
    affectedService: "VPN",
    priority: "MEDIUM",
    status: "OPEN",
    requester: EMMA,
    assignee: null,
    createdAt: "2026-12-18T09:00:00Z",
    updatedAt: "2026-12-18T09:00:00Z",
    resolvedAt: null,
    closedAt: null,
    sla: makeSla(),
    incident: null,
    availableTransitions: ["IN_PROGRESS", "WAITING_FOR_EMPLOYEE", "RESOLVED", "CLOSED"],
    ...overrides,
  };
}

export function pageOf<T>(items: T[], overrides: Partial<Page<T>> = {}): Page<T> {
  return { items, total: items.length, page: 1, pageSize: 20, ...overrides };
}

export function makeComment(overrides: Partial<TicketComment> = {}): TicketComment {
  return {
    id: "cccccccc-0000-0000-0000-000000000001",
    author: EMMA,
    body: "Still happening.",
    isInternal: false,
    createdAt: "2026-12-18T10:00:00Z",
    ...overrides,
  };
}

export function makeEvent(overrides: Partial<TicketEvent> = {}): TicketEvent {
  return {
    id: "eeeeeeee-0000-0000-0000-000000000001",
    action: "ticket.created",
    actor: EMMA,
    changes: {},
    createdAt: "2026-12-18T09:00:00Z",
    ...overrides,
  };
}

export const MEMBERS: Member[] = [
  { membershipId: "m1", userId: ME_ID, username: "alice.admin", email: null, role: "ORG_ADMIN" },
  { membershipId: "m2", userId: SAM_ID, username: "sam.agent", email: null, role: "SUPPORT_AGENT" },
  { membershipId: "m3", userId: EMMA_ID, username: "emma.employee", email: null, role: "EMPLOYEE" },
];

export const ANALYSIS_ID = "dddddddd-0000-0000-0000-000000000001";

/** A finished analysis of makeTicket(): category matches, service and priority differ. */
export function makeAnalysis(overrides: Partial<TicketAnalysis> = {}): TicketAnalysis {
  return {
    id: ANALYSIS_ID,
    status: "SUCCEEDED",
    category: "NETWORK",
    affectedService: "VPN gateway",
    priority: "HIGH",
    priorityReason: "Several people lose the VPN every hour.",
    summary: "The VPN disconnects every hour with error 809.",
    errorCode: null,
    provider: "ollama",
    model: "qwen3.5:4b-q4_K_M",
    durationMs: 18000,
    requestedBy: null,
    ticketChanged: false,
    createdAt: "2026-12-18T09:00:01Z",
    startedAt: "2026-12-18T09:00:02Z",
    completedAt: "2026-12-18T09:00:20Z",
    ...overrides,
  };
}
