import type {
  Citation,
  KnowledgeAnswer,
  KnowledgeDocument,
  KnowledgeDocumentSummary,
} from "../types/knowledge.ts";
import { ME } from "./ticketFixtures.ts";

export const DOC_ID = "dddddddd-0000-0000-0000-000000000001";
export const OTHER_DOC_ID = "dddddddd-0000-0000-0000-000000000002";

export const VPN_TEXT =
  "How to reset the VPN token.\n\nOpen the self-service portal and choose Reset token.";

export function makeSummary(
  overrides: Partial<KnowledgeDocumentSummary> = {},
): KnowledgeDocumentSummary {
  return {
    id: DOC_ID,
    title: "VPN token reset",
    filename: "vpn.txt",
    contentType: "text/plain",
    sizeBytes: 1536,
    charCount: VPN_TEXT.length,
    pageCount: null,
    visibility: "STAFF",
    uploadedBy: ME,
    createdAt: "2026-12-21T09:00:00Z",
    updatedAt: "2026-12-21T09:00:00Z",
    indexStatus: "READY",
    indexErrorCode: null,
    chunkCount: 1,
    ...overrides,
  };
}

export function makeDocument(overrides: Partial<KnowledgeDocument> = {}): KnowledgeDocument {
  return { ...makeSummary(), text: VPN_TEXT, ...overrides };
}

export function makeCitation(overrides: Partial<Citation> = {}): Citation {
  return {
    number: 1,
    documentId: DOC_ID,
    documentTitle: "VPN token reset",
    chunkIndex: 0,
    charStart: 0,
    charEnd: VPN_TEXT.length,
    excerpt: VPN_TEXT,
    ...overrides,
  };
}

export function makeAnswer(overrides: Partial<KnowledgeAnswer> = {}): KnowledgeAnswer {
  return {
    status: "ANSWERED",
    answer: "Open the self-service portal and choose Reset token [1].",
    aiGenerated: true,
    provider: "ollama",
    model: "qwen3.5:4b-q4_K_M",
    citations: [makeCitation()],
    ...overrides,
  };
}
