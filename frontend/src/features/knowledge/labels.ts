import type {
  DocumentType,
  DocumentVisibility,
  IndexStatus,
  KnowledgeDocumentSummary,
} from "../../types/knowledge.ts";

export const VISIBILITY_LABELS: Record<DocumentVisibility, string> = {
  STAFF: "Staff only",
  EVERYONE: "Everyone",
};

export const TYPE_LABELS: Record<DocumentType, string> = {
  "text/plain": "Text",
  "text/markdown": "Markdown",
  "application/pdf": "PDF",
};

export const INDEX_STATUS_LABELS: Record<IndexStatus, string> = {
  PENDING: "Waiting to index",
  RUNNING: "Indexing",
  READY: "Searchable",
  FAILED: "Indexing failed",
};

const INDEX_FAILURES: Record<string, string> = {
  AI_QUEUE_UNAVAILABLE: "The background queue was not reachable.",
  INDEX_ABANDONED: "Indexing did not finish in time.",
  LLM_NOT_CONFIGURED: "No embedding model is configured.",
  LLM_INPUT_TOO_LARGE: "A part of the text is too long for the embedding model.",
  LLM_TIMEOUT: "The embedding model took too long.",
  LLM_RATE_LIMITED: "The embedding model is busy.",
  LLM_UNAVAILABLE: "The embedding model was not reachable.",
  LLM_INVALID_OUTPUT: "The embedding model returned unusable vectors.",
};

export function indexFailureMessage(code: string | null): string {
  return (code !== null ? INDEX_FAILURES[code] : undefined) ?? "Indexing failed.";
}

export function isIndexing(document: KnowledgeDocumentSummary): boolean {
  return document.indexStatus === "PENDING" || document.indexStatus === "RUNNING";
}

/** 1536 → "1.5 KB" (1024-based, as the 10 MB limit). */
export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${String(bytes)} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
