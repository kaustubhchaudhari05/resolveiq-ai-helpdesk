import { useState, type SubmitEvent } from "react";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { FormField } from "../../components/FormField.tsx";
import { useAction } from "../../hooks/useAction.ts";
import { useApiQuery } from "../../hooks/useApiQuery.ts";
import { fieldErrorsOf } from "../../lib/api/fieldErrors.ts";
import { MAX_PAGE_SIZE, collectPages } from "../../lib/api/pages.ts";
import { addComment, listComments } from "../../services/ticketService.ts";
import { TEXT_MAX_LENGTH, type Ticket } from "../../types/ticket.ts";
import { formatDateTime, userLabel } from "./labels.ts";
import { checkText } from "./ticketForm.ts";
import { useWorkspace } from "./workspace.ts";
import { useRealtimeEvent } from "../realtime/realtimeContext.ts";

/** At most this many pages of 100 comments are shown. */
const MAX_COMMENT_PAGES = 10;

function CommentForm({ ticket, onPosted }: { ticket: Ticket; onPosted: () => void }) {
  const { organizationId, isStaff } = useWorkspace();
  const [body, setBody] = useState("");
  const [isInternal, setIsInternal] = useState(false);
  const [showErrors, setShowErrors] = useState(false);
  const action = useAction();
  const bodyError =
    (showErrors ? checkText("Comment", body, TEXT_MAX_LENGTH, true) : undefined) ??
    fieldErrorsOf(action.error).body;

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    setShowErrors(true);
    if (checkText("Comment", body, TEXT_MAX_LENGTH, true)) return;
    action.run(
      () => addComment(organizationId, ticket.number, { body: body.trim(), isInternal }),
      () => {
        setBody("");
        setIsInternal(false);
        setShowErrors(false);
        onPosted();
      },
    );
  };

  return (
    <form className="form" aria-label="Add a comment" noValidate onSubmit={handleSubmit}>
      <FormField
        label={isInternal ? "Internal note" : "Comment"}
        error={bodyError}
        {...(isInternal ? { hint: "Only support staff can see internal notes." } : {})}
      >
        {(props) => (
          <textarea
            {...props}
            rows={4}
            value={body}
            maxLength={TEXT_MAX_LENGTH}
            onChange={(event) => {
              setBody(event.target.value);
            }}
          />
        )}
      </FormField>
      {isStaff && (
        <label className="checkbox">
          <input
            type="checkbox"
            checked={isInternal}
            onChange={(event) => {
              setIsInternal(event.target.checked);
            }}
          />
          Internal note (hidden from the requester)
        </label>
      )}
      {action.message && <ErrorNotice message={action.message} />}
      <div className="form__actions">
        <button type="submit" className="button button--primary" disabled={action.busy}>
          {action.busy ? "Posting…" : isInternal ? "Add internal note" : "Post comment"}
        </button>
      </div>
    </form>
  );
}

/**
 * The conversation on a ticket, oldest first. Internal notes come back only
 * for users allowed to see them. After a comment is posted the ticket is
 * reloaded too: a requester's reply can change its status.
 */
export function TicketComments({
  ticket,
  onTicketChanged,
}: {
  ticket: Ticket;
  onTicketChanged: () => void;
}) {
  const { organizationId } = useWorkspace();
  const key = `${organizationId}/tickets/${String(ticket.number)}/comments`;
  const comments = useApiQuery(key, (signal) =>
    collectPages(
      (page) => listComments(organizationId, ticket.number, page, MAX_PAGE_SIZE, signal),
      MAX_COMMENT_PAGES,
    ),
  );
  useRealtimeEvent(["ticket.commented"], (event) => {
    if (event.type === "resync" || event.ticketNumber === ticket.number) comments.reload();
  });
  const { state } = comments;

  return (
    <section className="panel" aria-labelledby="comments-title">
      <h3 id="comments-title">Comments</h3>
      {state.status === "loading" && <p role="status">Loading comments…</p>}
      {state.status === "error" && (
        <ErrorNotice message={state.message} onRetry={comments.reload} />
      )}
      {state.status === "loaded" && state.data.items.length === 0 && <p>No comments yet.</p>}
      {state.status === "loaded" && state.data.items.length > 0 && (
        <ol className="comment-list">
          {state.data.items.map((comment) => (
            <li
              key={comment.id}
              className={comment.isInternal ? "comment comment--internal" : "comment"}
            >
              <p className="comment__meta">
                <strong>{userLabel(comment.author)}</strong>{" "}
                <time dateTime={comment.createdAt}>{formatDateTime(comment.createdAt)}</time>
                {comment.isInternal && <span className="badge badge--internal">Internal note</span>}
              </p>
              <p className="prewrap">{comment.body}</p>
            </li>
          ))}
        </ol>
      )}
      {state.status === "loaded" && state.data.truncated && (
        <p className="muted">
          Showing the first {state.data.items.length} of {state.data.total} comments.
        </p>
      )}
      {ticket.status === "CLOSED" ? (
        <p className="muted">This ticket is closed. New comments are not possible.</p>
      ) : (
        <CommentForm
          ticket={ticket}
          onPosted={() => {
            comments.reload();
            onTicketChanged();
          }}
        />
      )}
    </section>
  );
}
