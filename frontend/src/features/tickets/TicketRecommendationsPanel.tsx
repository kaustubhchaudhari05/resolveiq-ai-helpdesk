import { useState } from "react";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { useAction } from "../../hooks/useAction.ts";
import { getRecommendations } from "../../services/aiService.ts";
import type { TicketRecommendation } from "../../types/ai.ts";
import type { Ticket } from "../../types/ticket.ts";
import { CitationList } from "../knowledge/CitationList.tsx";
import { useWorkspace } from "./workspace.ts";

/** Plain-language text for results without steps (fixed, not AI-written). */
export const NO_STEPS_MESSAGES = {
  NOT_FOUND: "No document in the knowledge base matches this ticket.",
  NOT_SUPPORTED: "The matching documents do not describe steps for this ticket.",
} as const;

interface Result {
  recommendation: TicketRecommendation;
  /** The ticket version the steps were suggested for. */
  ticketUpdatedAt: string;
}

function Steps({ recommendation }: { recommendation: TicketRecommendation }) {
  if (recommendation.status !== "ANSWERED") {
    return <p>{NO_STEPS_MESSAGES[recommendation.status]}</p>;
  }
  return (
    <>
      <ol className="recommendation-steps">
        {recommendation.steps.map((step, index) => (
          <li key={index} className="prewrap">
            {step.text}
          </li>
        ))}
      </ol>
      {recommendation.model && (
        <p className="muted">
          Suggested by {recommendation.model}
          {recommendation.provider && ` (${recommendation.provider})`} from the sources below.
        </p>
      )}
      <h4>Sources</h4>
      <CitationList citations={recommendation.citations} />
    </>
  );
}

/**
 * Staff only: troubleshooting steps from the knowledge base, fetched when asked.
 * Read only: nothing is stored and the ticket is not changed.
 */
export function TicketRecommendationsPanel({ ticket }: { ticket: Ticket }) {
  const { organizationId } = useWorkspace();
  const action = useAction();
  const [result, setResult] = useState<Result | null>(null);

  const suggest = () => {
    const ticketUpdatedAt = ticket.updatedAt;
    action.run(
      () => getRecommendations(organizationId, ticket.number),
      (recommendation) => {
        setResult({ recommendation, ticketUpdatedAt });
      },
    );
  };

  const answered = result?.recommendation.aiGenerated === true;

  return (
    <section className="ai-panel" aria-labelledby="recommendations-title">
      <div className="ai-panel__header">
        <h3 id="recommendations-title">Resolution steps</h3>
        {answered && <span className="badge badge--ai">AI-generated · check the sources</span>}
      </div>
      <p className="muted">
        Suggested from your organization&apos;s knowledge base. Nothing is saved or changed.
      </p>
      <div className="button-row">
        <button type="button" className="button" disabled={action.busy} onClick={suggest}>
          {action.busy
            ? "Suggesting…"
            : result === null
              ? "Suggest resolution steps"
              : "Suggest again"}
        </button>
      </div>
      {action.busy && (
        <p role="status">Searching the documents. This can take up to a minute.</p>
      )}
      {action.message && <ErrorNotice message={action.message} />}
      {result !== null && !action.busy && (
        <>
          {result.ticketUpdatedAt !== ticket.updatedAt && (
            <div className="notice notice--warn">
              <p>The ticket changed after these steps were suggested.</p>
            </div>
          )}
          <Steps recommendation={result.recommendation} />
        </>
      )}
    </section>
  );
}
