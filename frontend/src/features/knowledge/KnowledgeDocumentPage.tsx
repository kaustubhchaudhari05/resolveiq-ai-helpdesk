import { useState, type SubmitEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { FormField } from "../../components/FormField.tsx";
import { useAction } from "../../hooks/useAction.ts";
import { isNotFound, useApiQuery } from "../../hooks/useApiQuery.ts";
import { usePollWhile } from "../../hooks/usePollWhile.ts";
import { fieldErrorsOf } from "../../lib/api/fieldErrors.ts";
import { isOneOf } from "../../lib/api/validate.ts";
import {
  deleteDocument,
  getDocument,
  reindexDocument,
  updateDocument,
} from "../../services/knowledgeService.ts";
import {
  DOCUMENT_VISIBILITIES,
  type DocumentChanges,
  type DocumentVisibility,
  type KnowledgeDocument,
} from "../../types/knowledge.ts";
import { formatDateTime, userLabel } from "../tickets/labels.ts";
import { useWorkspace } from "../tickets/workspace.ts";
import { TITLE_MAX_LENGTH, validateTitle } from "./documentForm.ts";
import { IndexStatusBadge, VisibilityBadge } from "./KnowledgeBadges.tsx";
import {
  formatSize,
  indexFailureMessage,
  isIndexing,
  TYPE_LABELS,
  VISIBILITY_LABELS,
} from "./labels.ts";
import { useRealtimeEvent } from "../realtime/realtimeContext.ts";

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isDocumentId(value: string | undefined): value is string {
  return value !== undefined && UUID_PATTERN.test(value);
}

/** Only the fields that differ from the document (an empty object = nothing to save). */
export function documentChanges(
  document: KnowledgeDocument,
  title: string,
  visibility: DocumentVisibility,
): DocumentChanges {
  const changes: DocumentChanges = {};
  if (title.trim() !== document.title) changes.title = title.trim();
  if (visibility !== document.visibility) changes.visibility = visibility;
  return changes;
}

function NotFound() {
  return (
    <section aria-labelledby="not-found-title">
      <h2 id="not-found-title">Document not found</h2>
      <p>It does not exist in this organization, or you do not have access to it.</p>
      <p>
        <Link to="/knowledge">Back to the knowledge base</Link>
      </p>
    </section>
  );
}

function DocumentEditor({
  document,
  onSaved,
  onCancel,
}: {
  document: KnowledgeDocument;
  onSaved: (document: KnowledgeDocument) => void;
  onCancel: () => void;
}) {
  const { organizationId } = useWorkspace();
  const action = useAction();
  const [title, setTitle] = useState(document.title);
  const [visibility, setVisibility] = useState(document.visibility);
  const [titleError, setTitleError] = useState<string | undefined>(undefined);

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const error = validateTitle(title);
    setTitleError(error);
    if (error !== undefined) return;
    const changes = documentChanges(document, title, visibility);
    if (Object.keys(changes).length === 0) {
      onCancel();
      return;
    }
    action.run(() => updateDocument(organizationId, document.id, changes), onSaved);
  };

  return (
    <form
      className="form form--compact"
      noValidate
      aria-label="Edit document"
      onSubmit={handleSubmit}
    >
      {action.message && <ErrorNotice message={action.message} />}
      <FormField label="Title" error={titleError ?? fieldErrorsOf(action.error).title}>
        {(props) => (
          <input
            {...props}
            type="text"
            value={title}
            maxLength={TITLE_MAX_LENGTH}
            required
            onChange={(event) => {
              setTitle(event.target.value);
            }}
          />
        )}
      </FormField>
      <FormField label="Visible to">
        {(props) => (
          <select
            {...props}
            value={visibility}
            onChange={(event) => {
              const value = event.target.value;
              if (isOneOf(DOCUMENT_VISIBILITIES, value)) setVisibility(value);
            }}
          >
            {DOCUMENT_VISIBILITIES.map((choice) => (
              <option key={choice} value={choice}>
                {VISIBILITY_LABELS[choice]}
              </option>
            ))}
          </select>
        )}
      </FormField>
      <div className="form__actions">
        <button type="submit" className="button button--primary" disabled={action.busy}>
          {action.busy ? "Saving…" : "Save"}
        </button>
        <button type="button" className="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function StaffActions({
  document,
  onUpdated,
  onEdit,
}: {
  document: KnowledgeDocument;
  onUpdated: (document: KnowledgeDocument) => void;
  onEdit: () => void;
}) {
  const { organizationId } = useWorkspace();
  const navigate = useNavigate();
  const action = useAction();
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  const reindex = () => {
    action.run(
      () => reindexDocument(organizationId, document.id),
      (summary) => {
        onUpdated({ ...document, ...summary });
      },
    );
  };
  const remove = () => {
    action.run(
      () => deleteDocument(organizationId, document.id),
      () => {
        void navigate("/knowledge");
      },
    );
  };

  return (
    <div>
      <div className="button-row">
        <button type="button" className="button button--small" onClick={onEdit}>
          Edit
        </button>
        <button
          type="button"
          className="button button--small"
          disabled={action.busy || isIndexing(document)}
          onClick={reindex}
        >
          Re-index
        </button>
        <button
          type="button"
          className="button button--small"
          disabled={action.busy}
          onClick={() => {
            setConfirmingDelete(true);
          }}
        >
          Delete
        </button>
      </div>
      {confirmingDelete && (
        <div className="notice notice--warn" role="alertdialog" aria-label="Confirm deleting">
          <p>The document and its search index are removed for good. Delete it?</p>
          <div className="button-row">
            <button
              type="button"
              className="button button--primary"
              disabled={action.busy}
              onClick={remove}
            >
              Yes, delete
            </button>
            <button
              type="button"
              className="button"
              onClick={() => {
                setConfirmingDelete(false);
              }}
            >
              Cancel
            </button>
          </div>
        </div>
      )}
      {action.message && <ErrorNotice message={action.message} />}
    </div>
  );
}

function DocumentView({
  document,
  refreshing,
  onUpdated,
}: {
  document: KnowledgeDocument;
  refreshing: boolean;
  onUpdated: (document: KnowledgeDocument) => void;
}) {
  const { isStaff } = useWorkspace();
  const [editing, setEditing] = useState(false);

  return (
    <article aria-labelledby="document-title" aria-busy={refreshing}>
      <p>
        <Link to="/knowledge">← Back to the knowledge base</Link>
      </p>
      <div className="page-heading">
        <h2 id="document-title">{document.title}</h2>
      </div>

      {isStaff &&
        (editing ? (
          <DocumentEditor
            document={document}
            onSaved={(saved) => {
              setEditing(false);
              onUpdated(saved);
            }}
            onCancel={() => {
              setEditing(false);
            }}
          />
        ) : (
          <StaffActions
            document={document}
            onUpdated={onUpdated}
            onEdit={() => {
              setEditing(true);
            }}
          />
        ))}

      <dl className="ticket-meta">
        <div>
          <dt>Visible to</dt>
          <dd>
            <VisibilityBadge visibility={document.visibility} />
          </dd>
        </div>
        <div>
          <dt>Search index</dt>
          <dd>
            <IndexStatusBadge document={document} />
            {document.indexStatus === "READY" && (
              <span className="muted">
                {" "}
                {document.chunkCount} {document.chunkCount === 1 ? "part" : "parts"}
              </span>
            )}
          </dd>
        </div>
        <div>
          <dt>File</dt>
          <dd>
            {document.filename} ({TYPE_LABELS[document.contentType]},{" "}
            {formatSize(document.sizeBytes)}
            {document.pageCount !== null && `, ${String(document.pageCount)} pages`})
          </dd>
        </div>
        <div>
          <dt>Uploaded by</dt>
          <dd>{document.uploadedBy ? userLabel(document.uploadedBy) : "Unknown user"}</dd>
        </div>
        <div>
          <dt>Uploaded</dt>
          <dd>{formatDateTime(document.createdAt)}</dd>
        </div>
        <div>
          <dt>Updated</dt>
          <dd>{formatDateTime(document.updatedAt)}</dd>
        </div>
      </dl>
      {document.indexStatus === "FAILED" && (
        <div className="notice notice--warn">
          <p>
            Not searchable: {indexFailureMessage(document.indexErrorCode)}
            {isStaff && " Try re-indexing."}
          </p>
        </div>
      )}

      <section aria-labelledby="document-text-title">
        <h3 id="document-text-title">Extracted text</h3>
        <p className="muted">
          {document.charCount.toLocaleString()} characters. Only this text is kept, not the
          original file.
        </p>
        <pre className="document-text" tabIndex={0}>
          {document.text}
        </pre>
      </section>
    </article>
  );
}

/** GET /knowledge/documents/{id}; staff can edit, re-index and delete. */
export function KnowledgeDocumentPage() {
  const { organizationId } = useWorkspace();
  const { documentId } = useParams();
  const validId = isDocumentId(documentId) ? documentId : null;
  const query = useApiQuery(
    validId === null ? null : `${organizationId}/knowledge/${validId}`,
    (signal) => getDocument(organizationId, validId ?? "", signal),
  );
  const { state, refreshing, reload, replace } = query;
  // A deletion by someone else reloads into "not found".
  useRealtimeEvent(["knowledge_document.changed"], (event) => {
    if (event.type === "resync" || event.documentId === validId) reload();
  });
  usePollWhile(query, state.status === "loaded" && isIndexing(state.data) ? state.data.id : null);

  if (validId === null) return <NotFound />;
  if (state.status === "loading") return <p role="status">Loading document…</p>;
  if (state.status === "error") {
    if (isNotFound(state.error)) return <NotFound />;
    return <ErrorNotice message={state.message} onRetry={reload} />;
  }
  return <DocumentView document={state.data} refreshing={refreshing} onUpdated={replace} />;
}
