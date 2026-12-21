import { apiRequest, type RequestOptions } from "../lib/api/client.ts";
import {
  invalidResponse,
  isArrayOf,
  isNullableString,
  isOneOf,
  isPageOf,
  isRecord,
} from "../lib/api/validate.ts";
import {
  ANSWER_STATUSES,
  DOCUMENT_TYPES,
  DOCUMENT_VISIBILITIES,
  INDEX_STATUSES,
  type Citation,
  type DocumentChanges,
  type KnowledgeAnswer,
  type KnowledgeDocument,
  type KnowledgeDocumentSummary,
  type UploadDocumentInput,
} from "../types/knowledge.ts";
import type { Page } from "../types/ticket.ts";
import { isUserRef } from "./ticketService.ts";

/** Uploads extract text on the server (PDFs can take a while). */
export const UPLOAD_TIMEOUT_MS = 60_000;
/** Answers are written by the model synchronously: slow on a CPU, especially cold. */
export const ASK_TIMEOUT_MS = 180_000;

export function isDocumentSummary(value: unknown): value is KnowledgeDocumentSummary {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    typeof value.title === "string" &&
    typeof value.filename === "string" &&
    isOneOf(DOCUMENT_TYPES, value.contentType) &&
    typeof value.sizeBytes === "number" &&
    typeof value.charCount === "number" &&
    (value.pageCount === null || typeof value.pageCount === "number") &&
    isOneOf(DOCUMENT_VISIBILITIES, value.visibility) &&
    (value.uploadedBy === null || isUserRef(value.uploadedBy)) &&
    typeof value.createdAt === "string" &&
    typeof value.updatedAt === "string" &&
    isOneOf(INDEX_STATUSES, value.indexStatus) &&
    isNullableString(value.indexErrorCode) &&
    typeof value.chunkCount === "number"
  );
}

function isDocument(value: unknown): value is KnowledgeDocument {
  return isDocumentSummary(value) && "text" in value && typeof value.text === "string";
}

function isDocumentPage(value: unknown): value is Page<KnowledgeDocumentSummary> {
  return isPageOf(value, isDocumentSummary);
}

export function isCitation(value: unknown): value is Citation {
  return (
    isRecord(value) &&
    typeof value.number === "number" &&
    typeof value.documentId === "string" &&
    typeof value.documentTitle === "string" &&
    typeof value.chunkIndex === "number" &&
    typeof value.charStart === "number" &&
    typeof value.charEnd === "number" &&
    typeof value.excerpt === "string"
  );
}

function isAnswer(value: unknown): value is KnowledgeAnswer {
  return (
    isRecord(value) &&
    isOneOf(ANSWER_STATUSES, value.status) &&
    typeof value.answer === "string" &&
    typeof value.aiGenerated === "boolean" &&
    isNullableString(value.provider) &&
    isNullableString(value.model) &&
    isArrayOf(value.citations, isCitation)
  );
}

function options(organizationId: string, signal?: AbortSignal): RequestOptions {
  return signal ? { organizationId, signal } : { organizationId };
}

async function fetchChecked<T>(
  path: string,
  request: RequestOptions,
  guard: (value: unknown) => value is T,
): Promise<T> {
  const data = await apiRequest<unknown>(path, request);
  if (!guard(data)) throw invalidResponse();
  return data;
}

function documentPath(documentId: string): string {
  return `/knowledge/documents/${encodeURIComponent(documentId)}`;
}

export function listDocuments(
  organizationId: string,
  page: number,
  pageSize: number,
  signal?: AbortSignal,
): Promise<Page<KnowledgeDocumentSummary>> {
  const params = new URLSearchParams({ page: String(page), pageSize: String(pageSize) });
  return fetchChecked(
    `/knowledge/documents?${params.toString()}`,
    options(organizationId, signal),
    isDocumentPage,
  );
}

export function getDocument(
  organizationId: string,
  documentId: string,
  signal?: AbortSignal,
): Promise<KnowledgeDocument> {
  return fetchChecked(documentPath(documentId), options(organizationId, signal), isDocument);
}

/** Multipart upload; the server extracts the text and queues indexing. */
export function uploadDocument(
  organizationId: string,
  input: UploadDocumentInput,
): Promise<KnowledgeDocument> {
  const form = new FormData();
  form.append("file", input.file);
  if (input.title.trim() !== "") form.append("title", input.title.trim());
  form.append("visibility", input.visibility);
  return fetchChecked(
    "/knowledge/documents",
    { organizationId, method: "POST", body: form, timeoutMs: UPLOAD_TIMEOUT_MS },
    isDocument,
  );
}

export function updateDocument(
  organizationId: string,
  documentId: string,
  changes: DocumentChanges,
): Promise<KnowledgeDocument> {
  return fetchChecked(
    documentPath(documentId),
    { organizationId, method: "PATCH", body: changes },
    isDocument,
  );
}

export async function deleteDocument(organizationId: string, documentId: string): Promise<void> {
  await apiRequest<unknown>(documentPath(documentId), { organizationId, method: "DELETE" });
}

/** Queues a new indexing run (202); the summary comes back PENDING. */
export function reindexDocument(
  organizationId: string,
  documentId: string,
): Promise<KnowledgeDocumentSummary> {
  return fetchChecked(
    `${documentPath(documentId)}/reindex`,
    { organizationId, method: "POST" },
    isDocumentSummary,
  );
}

export function askKnowledge(organizationId: string, question: string): Promise<KnowledgeAnswer> {
  return fetchChecked(
    "/knowledge/ask",
    { organizationId, method: "POST", body: { question }, timeoutMs: ASK_TIMEOUT_MS },
    isAnswer,
  );
}
