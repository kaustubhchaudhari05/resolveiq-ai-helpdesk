import { useState, type SubmitEvent } from "react";
import { Link } from "react-router";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { FormField } from "../../components/FormField.tsx";
import { useAction } from "../../hooks/useAction.ts";
import { askKnowledge } from "../../services/knowledgeService.ts";
import type { KnowledgeAnswer } from "../../types/knowledge.ts";
import { useWorkspace } from "../tickets/workspace.ts";
import { CitationList } from "./CitationList.tsx";
import { QUESTION_MAX_LENGTH, validateQuestion } from "./documentForm.ts";

interface Asked {
  question: string;
  answer: KnowledgeAnswer;
}

function AnswerView({ asked }: { asked: Asked }) {
  const { question, answer } = asked;
  if (!answer.aiGenerated) {
    // NOT_FOUND / NOT_SUPPORTED: a fixed text from the server, not model output.
    return (
      <section className="panel" aria-labelledby="answer-title">
        <h3 id="answer-title">No answer found</h3>
        <p className="muted">You asked: {question}</p>
        <p>{answer.answer}</p>
        <p>
          Try other words, or <Link to="/tickets/new">create a ticket</Link>.
        </p>
      </section>
    );
  }
  return (
    <section className="ai-panel" aria-labelledby="answer-title">
      <div className="ai-panel__header">
        <h3 id="answer-title">Answer</h3>
        <span className="badge badge--ai">AI-generated · check the sources</span>
      </div>
      <p className="muted">You asked: {question}</p>
      <p className="prewrap">{answer.answer}</p>
      {answer.model && (
        <p className="muted">
          Written by {answer.model}
          {answer.provider && ` (${answer.provider})`} from the sources below.
        </p>
      )}
      <h4>Sources</h4>
      <CitationList citations={answer.citations} />
    </section>
  );
}

/** POST /knowledge/ask. Only the latest answer is shown; nothing is stored. */
export function AskPage() {
  const { organizationId } = useWorkspace();
  const action = useAction();
  const [question, setQuestion] = useState("");
  const [error, setError] = useState<string | undefined>(undefined);
  const [asked, setAsked] = useState<Asked | null>(null);

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found = validateQuestion(question);
    setError(found);
    if (found !== undefined || action.busy) return;
    const sent = question.trim();
    setAsked(null);
    action.run(
      () => askKnowledge(organizationId, sent),
      (answer) => {
        setAsked({ question: sent, answer });
      },
    );
  };

  return (
    <section aria-labelledby="ask-title">
      <div className="page-heading">
        <h2 id="ask-title">Ask the knowledge base</h2>
        <Link className="button" to="/knowledge">
          Browse documents
        </Link>
      </div>
      <form className="form" noValidate onSubmit={handleSubmit}>
        <FormField
          label="Question"
          hint="Answers use only your organization's documents and name their sources."
          error={error}
        >
          {(props) => (
            <textarea
              {...props}
              rows={3}
              value={question}
              maxLength={QUESTION_MAX_LENGTH}
              required
              onChange={(event) => {
                setQuestion(event.target.value);
              }}
            />
          )}
        </FormField>
        <div className="form__actions">
          <button type="submit" className="button button--primary" disabled={action.busy}>
            {action.busy ? "Asking…" : "Ask"}
          </button>
        </div>
      </form>

      {action.busy && (
        <p role="status">
          Searching the documents and writing an answer. This can take up to a minute.
        </p>
      )}
      {action.message && <ErrorNotice message={action.message} />}
      {asked && <AnswerView asked={asked} />}
    </section>
  );
}
