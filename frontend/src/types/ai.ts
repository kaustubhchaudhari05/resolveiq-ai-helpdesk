import type { AnswerStatus, Citation } from "./knowledge.ts";
import type { TicketCategory, TicketPriority, UserRef } from "./ticket.ts";

export const ANALYSIS_STATUSES = ["PENDING", "RUNNING", "SUCCEEDED", "FAILED"] as const;
export type AnalysisStatus = (typeof ANALYSIS_STATUSES)[number];

/** Suggestions staff may copy onto the ticket. */
export const SUGGESTION_FIELDS = ["category", "affectedService", "priority"] as const;
export type SuggestionField = (typeof SUGGESTION_FIELDS)[number];

/** GET /tickets/{number}/ai-analysis: AI-generated suggestions for staff. */
export interface TicketAnalysis {
  id: string;
  status: AnalysisStatus;
  category: TicketCategory | null;
  affectedService: string | null;
  priority: TicketPriority | null;
  priorityReason: string | null;
  summary: string | null;
  /** Stable code when FAILED (e.g. LLM_TIMEOUT). */
  errorCode: string | null;
  provider: string | null;
  model: string | null;
  durationMs: number | null;
  /** null: started automatically when the ticket was created. */
  requestedBy: UserRef | null;
  /** The ticket text the model read was edited afterwards. */
  ticketChanged: boolean;
  createdAt: string;
  startedAt: string | null;
  completedAt: string | null;
}

/** One troubleshooting step; `citations` are the [n] numbers it cites. */
export interface RecommendationStep {
  text: string;
  citations: number[];
}

/**
 * POST /tickets/{number}/recommendations: AI-generated steps, each citing
 * knowledge-base sources. NOT_FOUND / NOT_SUPPORTED come without steps.
 */
export interface TicketRecommendation {
  status: AnswerStatus;
  steps: RecommendationStep[];
  citations: Citation[];
  aiGenerated: boolean;
  provider: string | null;
  model: string | null;
}
