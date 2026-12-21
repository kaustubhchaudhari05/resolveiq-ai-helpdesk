import type { UserRef } from "./ticket.ts";

export const DOCUMENT_VISIBILITIES = ["STAFF", "EVERYONE"] as const;
export type DocumentVisibility = (typeof DOCUMENT_VISIBILITIES)[number];

export const DOCUMENT_TYPES = ["text/plain", "text/markdown", "application/pdf"] as const;
export type DocumentType = (typeof DOCUMENT_TYPES)[number];

export const INDEX_STATUSES = ["PENDING", "RUNNING", "READY", "FAILED"] as const;
export type IndexStatus = (typeof INDEX_STATUSES)[number];

/** An item of GET /knowledge/documents. */
export interface KnowledgeDocumentSummary {
  id: string;
  title: string;
  filename: string;
  contentType: DocumentType;
  sizeBytes: number;
  charCount: number;
  /** Set for PDFs only. */
  pageCount: number | null;
  visibility: DocumentVisibility;
  /** null when the uploader's account was removed. */
  uploadedBy: UserRef | null;
  createdAt: string;
  updatedAt: string;
  indexStatus: IndexStatus;
  /** Stable code when FAILED (e.g. LLM_UNAVAILABLE). */
  indexErrorCode: string | null;
  chunkCount: number;
}

/** GET /knowledge/documents/{id}: the summary plus the extracted text. */
export interface KnowledgeDocument extends KnowledgeDocumentSummary {
  text: string;
}

export interface UploadDocumentInput {
  file: File;
  /** Blank: the server uses the file name. */
  title: string;
  visibility: DocumentVisibility;
}

export interface DocumentChanges {
  title?: string;
  visibility?: DocumentVisibility;
}

export const ANSWER_STATUSES = ["ANSWERED", "NOT_FOUND", "NOT_SUPPORTED"] as const;
export type AnswerStatus = (typeof ANSWER_STATUSES)[number];

/** A numbered source of an AI answer; `excerpt` is the document's text, word for word. */
export interface Citation {
  number: number;
  documentId: string;
  documentTitle: string;
  chunkIndex: number;
  charStart: number;
  charEnd: number;
  excerpt: string;
}

/** POST /knowledge/ask. Only ANSWERED text is AI-generated; the others are fixed. */
export interface KnowledgeAnswer {
  status: AnswerStatus;
  answer: string;
  aiGenerated: boolean;
  provider: string | null;
  model: string | null;
  citations: Citation[];
}
