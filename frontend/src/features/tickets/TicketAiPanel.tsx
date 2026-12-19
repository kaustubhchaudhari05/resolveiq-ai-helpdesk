import { useState, type SubmitEvent } from "react";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { useAction } from "../../hooks/useAction.ts";
import { ApiError } from "../../lib/api/client.ts";
import { isOneOf } from "../../lib/api/validate.ts";
import { applySuggestions, requestTicketAnalysis } from "../../services/aiService.ts";
import { SUGGESTION_FIELDS, type SuggestionField, type TicketAnalysis } from "../../types/ai.ts";
import { TICKET_CATEGORIES, TICKET_PRIORITIES, type Ticket } from "../../types/ticket.ts";
import { CATEGORY_LABELS, PRIORITY_LABELS, formatDateTime } from "./labels.ts";
import { isActive, useTicketAnalysis } from "./useTicketAnalysis.ts";
import { useWorkspace } from "./workspace.ts";

const FIELD_LABELS: Record<SuggestionField, string> = {
  category: "Category",
  affectedService: "Affected service",
  priority: "Priority",
};

const FAILURE_MESSAGES: Record<string, string> = {
  LLM_TIMEOUT: "The AI model took too long to answer.",
  LLM_UNAVAILABLE: "The AI model is not reachable right now.",
  LLM_RATE_LIMITED: "The AI model is busy right now.",
  LLM_INVALID_OUTPUT: "The AI model gave an answer that could not be used.",
  LLM_NOT_CONFIGURED: "AI is not set up correctly (the model may be missing).",
  LLM_INPUT_TOO_LARGE: "The ticket is too long for the AI model.",
  AI_QUEUE_UNAVAILABLE: "The analysis could not be started: the background service is down.",
  AI_ANALYSIS_ABANDONED: "The analysis did not finish in time.",
  TICKET_CLOSED: "The ticket was closed before it could be analysed.",
};

export function failureMessage(code: string | null): string {
  return (code !== null ? FAILURE_MESSAGES[code] : undefined) ?? "The analysis failed.";
}

/** Display text of a ticket's or an analysis's value of `field`; null = not set. */
function shown(field: SuggestionField, value: string | null): string | null {
  if (value === null) return null;
  if (field === "category" && isOneOf(TICKET_CATEGORIES, value)) return CATEGORY_LABELS[value];
  if (field === "priority" && isOneOf(TICKET_PRIORITIES, value)) return PRIORITY_LABELS[value];
  return value;
}

function ticketValue(ticket: Ticket, field: SuggestionField): string | null {
  return ticket[field];
}

function suggestedValue(analysis: TicketAnalysis, field: SuggestionField): string | null {
  return analysis[field];
}

/** A suggestion can be applied when there is one and it differs from the ticket. */
export function applicableFields(ticket: Ticket, analysis: TicketAnalysis): SuggestionField[] {
  return SUGGESTION_FIELDS.filter((field) => {
    const suggested = suggestedValue(analysis, field);
    return suggested !== null && suggested !== ticketValue(ticket, field);
  });
}

function hasCode(error: unknown, code: string): boolean {
  return error instanceof ApiError && error.code === code;
}

interface Choice {
  analysisId: string;
  ticketUpdatedAt: string;
  fields: SuggestionField[];
}

function Suggestions({
  ticket,
  analysis,
  closed,
  onUpdated,
  onOutdated,
}: {
  ticket: Ticket;
  analysis: TicketAnalysis;
  closed: boolean;
  onUpdated: (ticket: Ticket) => void;
  onOutdated: () => void;
}) {
  const { organizationId } = useWorkspace();
  const action = useAction();
  const applicable = applicableFields(ticket, analysis);
  // The choice belongs to one analysis and one ticket version; otherwise every
  // applicable suggestion starts ticked.
  const [choice, setChoice] = useState<Choice | null>(null);
  const current =
    choice !== null &&
    choice.analysisId === analysis.id &&
    choice.ticketUpdatedAt === ticket.updatedAt
      ? choice.fields
      : applicable;
  const selected = current.filter((field) => applicable.includes(field));

  const toggle = (field: SuggestionField, on: boolean) => {
    action.reset();
    setChoice({
      analysisId: analysis.id,
      ticketUpdatedAt: ticket.updatedAt,
      fields: on ? [...selected, field] : selected.filter((item) => item !== field),
    });
  };

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (selected.length === 0) return;
    action.run(
      () =>
        applySuggestions(organizationId, ticket.number, analysis.id, selected).catch(
          (error: unknown) => {
            if (hasCode(error, "AI_ANALYSIS_OUTDATED")) onOutdated();
            throw error;
          },
        ),
      onUpdated,
    );
  };

  return (
    <form aria-label="Apply AI suggestions" onSubmit={handleSubmit}>
      {analysis.ticketChanged && (
        <div className="notice notice--warn">
          <p>
            The ticket text changed after this analysis — check the suggestions or run a new
            analysis.
          </p>
        </div>
      )}
      {analysis.summary !== null && (
        <p>
          <strong>Summary:</strong> {analysis.summary}
        </p>
      )}
      <div className="table-wrap">
        <table className="data-table ai-table">
          <caption className="visually-hidden">Suggested ticket fields</caption>
          <thead>
            <tr>
              <th scope="col">Field</th>
              <th scope="col">Current</th>
              <th scope="col">Suggested</th>
              {!closed && <th scope="col">Apply</th>}
            </tr>
          </thead>
          <tbody>
            {SUGGESTION_FIELDS.map((field) => {
              const suggested = shown(field, suggestedValue(analysis, field));
              const canApply = applicable.includes(field);
              return (
                <tr key={field}>
                  <th scope="row">{FIELD_LABELS[field]}</th>
                  <td>{shown(field, ticketValue(ticket, field)) ?? "Not set"}</td>
                  <td>
                    {suggested ?? <span className="muted">No suggestion</span>}
                    {field === "priority" && analysis.priorityReason !== null && (
                      <span className="ai-reason">{analysis.priorityReason}</span>
                    )}
                  </td>
                  {!closed && (
                    <td>
                      {canApply ? (
                        <input
                          type="checkbox"
                          aria-label={`Apply suggested ${FIELD_LABELS[field].toLowerCase()}`}
                          checked={selected.includes(field)}
                          disabled={action.busy}
                          onChange={(event) => {
                            toggle(field, event.target.checked);
                          }}
                        />
                      ) : (
                        <span className="muted">{suggested === null ? "—" : "Matches"}</span>
                      )}
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {!closed && (
        <div className="button-row">
          <button
            type="submit"
            className="button button--primary"
            disabled={action.busy || selected.length === 0}
          >
            {action.busy ? "Applying…" : "Apply selected"}
          </button>
        </div>
      )}
      {action.message && <ErrorNotice message={action.message} />}
    </form>
  );
}

/**
 * Staff-only panel with the ticket's AI analysis: summary and suggested fields,
 * clearly marked as AI-generated. Nothing changes until staff apply suggestions.
 */
export function TicketAiPanel({
  ticket,
  onUpdated,
}: {
  ticket: Ticket;
  onUpdated: (ticket: Ticket) => void;
}) {
  const { organizationId } = useWorkspace();
  const query = useTicketAnalysis(organizationId, ticket.number);
  const request = useAction();
  const closed = ticket.status === "CLOSED";
  const { state } = query;

  const start = () => {
    request.run(
      () =>
        requestTicketAnalysis(organizationId, ticket.number).catch((error: unknown) => {
          // Someone else started one meanwhile: show it.
          if (hasCode(error, "AI_ANALYSIS_IN_PROGRESS")) query.reload();
          throw error;
        }),
      query.replace,
    );
  };

  const startButton = (label: string) =>
    closed ? null : (
      <button type="button" className="button" disabled={request.busy} onClick={start}>
        {request.busy ? "Starting…" : label}
      </button>
    );

  let body;
  if (state.status === "loading") {
    body = <p role="status">Loading AI suggestions…</p>;
  } else if (state.status === "error") {
    body = <ErrorNotice message={state.message} onRetry={query.reload} />;
  } else if (state.data === null) {
    body = (
      <>
        <p>No AI analysis yet.</p>
        <div className="button-row">{startButton("Analyse")}</div>
      </>
    );
  } else if (isActive(state.data)) {
    body = (
      <p role="status" aria-live="polite">
        Analysing… This can take a minute.
      </p>
    );
  } else if (state.data.status === "FAILED") {
    body = (
      <>
        <div className="notice notice--warn">
          <p>{failureMessage(state.data.errorCode)}</p>
        </div>
        <div className="button-row">{startButton("Try again")}</div>
      </>
    );
  } else {
    const analysis = state.data;
    body = (
      <>
        <p className="muted">
          {analysis.model ?? "Unknown model"}
          {analysis.completedAt !== null && ` · ${formatDateTime(analysis.completedAt)}`}
        </p>
        <Suggestions
          ticket={ticket}
          analysis={analysis}
          closed={closed}
          onUpdated={onUpdated}
          onOutdated={query.reload}
        />
        <div className="button-row">{startButton("Run new analysis")}</div>
      </>
    );
  }

  return (
    <section className="ai-panel" aria-labelledby="ai-panel-title">
      <div className="ai-panel__header">
        <h3 id="ai-panel-title">AI suggestions</h3>
        <span className="badge badge--ai">AI-generated · check before applying</span>
      </div>
      {body}
      {request.message && <ErrorNotice message={request.message} />}
    </section>
  );
}
