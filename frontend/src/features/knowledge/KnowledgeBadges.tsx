import type { DocumentVisibility, KnowledgeDocumentSummary } from "../../types/knowledge.ts";
import { INDEX_STATUS_LABELS, VISIBILITY_LABELS } from "./labels.ts";

export function VisibilityBadge({ visibility }: { visibility: DocumentVisibility }) {
  return (
    <span className={`badge badge--visibility-${visibility.toLowerCase()}`}>
      {VISIBILITY_LABELS[visibility]}
    </span>
  );
}

export function IndexStatusBadge({ document }: { document: KnowledgeDocumentSummary }) {
  return (
    <span className={`badge badge--index-${document.indexStatus.toLowerCase()}`}>
      {INDEX_STATUS_LABELS[document.indexStatus]}
    </span>
  );
}
