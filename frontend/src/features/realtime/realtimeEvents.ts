/**
 * Messages on the realtime socket (GET /api/v1/ws). Events name what changed by
 * id only; pages reload the data over REST, where every permission is checked.
 */

export type RealtimeEvent =
  | { type: "ticket.changed"; ticketNumber: number; updatedAt: string }
  | { type: "ticket.commented"; ticketNumber: number; isInternal: boolean }
  | { type: "ai_analysis.changed"; ticketNumber: number; status: string }
  | { type: "knowledge_document.changed"; documentId: string; indexStatus: string | null }
  | { type: "membership.changed" }
  | { type: "notification.created"; notificationId: string }
  | { type: "incident.changed"; incidentNumber: number }
  /** Local: the socket is live again after a gap; events may have been missed. */
  | { type: "resync" };

export type RealtimeEventType = RealtimeEvent["type"];

export type ServerMessage = { type: "ready" } | { type: "ping" } | RealtimeEvent;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const isNumber = (value: unknown): value is number =>
  typeof value === "number" && Number.isInteger(value);
const isString = (value: unknown): value is string => typeof value === "string";

/** Parses a server message; null for anything unknown or malformed (ignored). */
export function parseServerMessage(text: string): ServerMessage | null {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return null;
  }
  if (!isRecord(data)) return null;
  switch (data.type) {
    case "ready":
    case "ping":
    case "membership.changed":
      return { type: data.type };
    case "ticket.changed":
      return isNumber(data.ticketNumber) && isString(data.updatedAt)
        ? { type: data.type, ticketNumber: data.ticketNumber, updatedAt: data.updatedAt }
        : null;
    case "ticket.commented":
      return isNumber(data.ticketNumber) && typeof data.isInternal === "boolean"
        ? { type: data.type, ticketNumber: data.ticketNumber, isInternal: data.isInternal }
        : null;
    case "ai_analysis.changed":
      return isNumber(data.ticketNumber) && isString(data.status)
        ? { type: data.type, ticketNumber: data.ticketNumber, status: data.status }
        : null;
    case "incident.changed":
      return isNumber(data.incidentNumber)
        ? { type: data.type, incidentNumber: data.incidentNumber }
        : null;
    case "notification.created":
      return isString(data.notificationId)
        ? { type: data.type, notificationId: data.notificationId }
        : null;
    case "knowledge_document.changed":
      return isString(data.documentId) && (data.indexStatus === null || isString(data.indexStatus))
        ? { type: data.type, documentId: data.documentId, indexStatus: data.indexStatus }
        : null;
    default:
      return null;
  }
}
