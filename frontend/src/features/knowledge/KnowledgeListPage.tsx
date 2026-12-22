import { Link, useSearchParams } from "react-router";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { useApiQuery } from "../../hooks/useApiQuery.ts";
import { usePollWhile } from "../../hooks/usePollWhile.ts";
import { listDocuments } from "../../services/knowledgeService.ts";
import type { KnowledgeDocumentSummary } from "../../types/knowledge.ts";
import { formatDateTime, userLabel } from "../tickets/labels.ts";
import { useWorkspace } from "../tickets/workspace.ts";
import { DocumentUploadForm } from "./DocumentUploadForm.tsx";
import { IndexStatusBadge, VisibilityBadge } from "./KnowledgeBadges.tsx";
import { formatSize, isIndexing, TYPE_LABELS } from "./labels.ts";
import { useRealtimeEvent } from "../realtime/realtimeContext.ts";

export const PAGE_SIZE = 20;

/** "3" → 3; anything else → 1. */
export function parsePage(value: string | null): number {
  if (value === null || !/^[1-9]\d{0,3}$/.test(value)) return 1;
  return Number(value);
}

/** Ids of the documents still being indexed, as one key (null = none). */
export function indexingKey(documents: KnowledgeDocumentSummary[]): string | null {
  const ids = documents.filter(isIndexing).map((document) => document.id);
  return ids.length > 0 ? ids.join(",") : null;
}

function DocumentTable({ documents }: { documents: KnowledgeDocumentSummary[] }) {
  return (
    <div className="table-wrap">
      <table className="data-table">
        <caption className="visually-hidden">Documents</caption>
        <thead>
          <tr>
            <th scope="col">Title</th>
            <th scope="col">Visible to</th>
            <th scope="col">Status</th>
            <th scope="col">Type</th>
            <th scope="col">Size</th>
            <th scope="col">Uploaded by</th>
            <th scope="col">Uploaded</th>
          </tr>
        </thead>
        <tbody>
          {documents.map((document) => (
            <tr key={document.id}>
              <td>
                <Link to={`/knowledge/${document.id}`}>{document.title}</Link>
              </td>
              <td>
                <VisibilityBadge visibility={document.visibility} />
              </td>
              <td>
                <IndexStatusBadge document={document} />
              </td>
              <td>{TYPE_LABELS[document.contentType]}</td>
              <td>{formatSize(document.sizeBytes)}</td>
              <td>{document.uploadedBy ? userLabel(document.uploadedBy) : "—"}</td>
              <td>{formatDateTime(document.createdAt)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** GET /knowledge/documents, newest first; staff can upload here. */
export function KnowledgeListPage() {
  const { organizationId, isStaff } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const page = parsePage(params.get("page"));
  const query = useApiQuery(`${organizationId}/knowledge?page=${String(page)}`, (signal) =>
    listDocuments(organizationId, page, PAGE_SIZE, signal),
  );
  const { state, reload } = query;
  useRealtimeEvent(["knowledge_document.changed"], reload);
  usePollWhile(query, state.status === "loaded" ? indexingKey(state.data.items) : null);

  const pageCount =
    state.status === "loaded" ? Math.max(1, Math.ceil(state.data.total / state.data.pageSize)) : 1;
  const goTo = (target: number) => {
    setParams(target > 1 ? { page: String(target) } : {});
  };

  return (
    <section aria-labelledby="knowledge-title">
      <div className="page-heading">
        <h2 id="knowledge-title">Knowledge base</h2>
        <Link className="button button--primary" to="/ask">
          Ask a question
        </Link>
      </div>
      {!isStaff && <p className="muted">Documents your support team shares with everyone.</p>}

      {isStaff && (
        <details className="panel">
          <summary>Upload a document</summary>
          <DocumentUploadForm organizationId={organizationId} />
        </details>
      )}

      {state.status === "loading" && <p role="status">Loading documents…</p>}
      {state.status === "error" && <ErrorNotice message={state.message} onRetry={reload} />}
      {state.status === "loaded" && state.data.items.length === 0 && (
        <div className="empty-state">
          {page > 1 ? (
            <p>No documents on this page.</p>
          ) : (
            <p>
              No documents yet.
              {isStaff && " Upload the first one above."}
            </p>
          )}
        </div>
      )}
      {state.status === "loaded" && state.data.items.length > 0 && (
        <>
          <DocumentTable documents={state.data.items} />
          <nav className="pagination" aria-label="Pages">
            <button
              type="button"
              className="button button--small"
              disabled={page <= 1}
              onClick={() => {
                goTo(page - 1);
              }}
            >
              Previous
            </button>
            <span>
              Page {page} of {pageCount} ({state.data.total}{" "}
              {state.data.total === 1 ? "document" : "documents"})
            </span>
            <button
              type="button"
              className="button button--small"
              disabled={page >= pageCount}
              onClick={() => {
                goTo(page + 1);
              }}
            >
              Next
            </button>
          </nav>
        </>
      )}
    </section>
  );
}
