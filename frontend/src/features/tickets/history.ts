import { isOneOf, isRecord } from "../../lib/api/validate.ts";
import {
  TICKET_CATEGORIES,
  TICKET_PRIORITIES,
  TICKET_STATUSES,
  type TicketEvent,
  type UserRef,
} from "../../types/ticket.ts";
import { CATEGORY_LABELS, PRIORITY_LABELS, STATUS_LABELS } from "./labels.ts";

/** Name for a user id, or null when the page does not know that user. */
export type NameLookup = (userId: string) => string | null;

interface Change {
  from: unknown;
  to: unknown;
}

function asChange(value: unknown): Change | null {
  return isRecord(value) && "from" in value && "to" in value
    ? { from: value.from, to: value.to }
    : null;
}

function statusName(value: unknown): string {
  return isOneOf(TICKET_STATUSES, value) ? STATUS_LABELS[value] : "unknown";
}

function priorityName(value: unknown): string {
  return isOneOf(TICKET_PRIORITIES, value) ? PRIORITY_LABELS[value] : "unknown";
}

function categoryName(value: unknown): string {
  if (value === null) return "none";
  return isOneOf(TICKET_CATEGORIES, value) ? CATEGORY_LABELS[value] : "unknown";
}

const TEXT_FIELDS: Record<string, string> = {
  title: "title",
  description: "description",
  affectedService: "affected service",
};

/** Field changes of an update; text changes only as "<verb> the <field>". */
function fieldPhrases(changes: Record<string, unknown>, textVerb: string): string[] {
  const phrases: string[] = [];
  for (const [key, label] of Object.entries(TEXT_FIELDS)) {
    if (key in changes) phrases.push(`${textVerb} the ${label}`);
  }
  const priority = asChange(changes.priority);
  if (priority) {
    phrases.push(
      `changed priority from ${priorityName(priority.from)} to ${priorityName(priority.to)}`,
    );
  }
  const category = asChange(changes.category);
  if (category) {
    phrases.push(
      `changed category from ${categoryName(category.from)} to ${categoryName(category.to)}`,
    );
  }
  return phrases;
}

/**
 * What a history entry did, as short phrases ("changed priority from Low to
 * High"). Text changes are recorded without the text, so only "edited the
 * title" can be shown.
 */
export function describeEvent(event: TicketEvent, nameOf: NameLookup): string[] {
  const { changes } = event;
  switch (event.action) {
    case "ticket.created":
      return ["created the ticket"];
    case "ticket.status_changed": {
      const status = asChange(changes.status);
      return status
        ? [`changed status from ${statusName(status.from)} to ${statusName(status.to)}`]
        : ["changed the status"];
    }
    case "ticket.assignee_changed": {
      const assignee = asChange(changes.assigneeId);
      if (assignee === null) return ["changed the assignee"];
      if (assignee.to === null) return ["unassigned the ticket"];
      const name = typeof assignee.to === "string" ? nameOf(assignee.to) : null;
      return [name ? `assigned the ticket to ${name}` : "changed the assignee"];
    }
    case "ticket.updated": {
      const phrases = fieldPhrases(changes, "edited");
      return phrases.length > 0 ? phrases : ["updated the ticket"];
    }
    case "ticket.ai_suggestion_applied":
      return ["applied AI suggestions", ...fieldPhrases(changes, "set")];
    case "ticket.incident_changed": {
      const incident = asChange(changes.incidentNumber);
      const name = (value: unknown) => (typeof value === "number" ? `INC-${String(value)}` : null);
      const to = name(incident?.to);
      if (to) return [`linked the ticket to incident ${to}`];
      const from = name(incident?.from);
      return [from ? `removed the ticket from incident ${from}` : "changed the incident"];
    }
    case "ticket.sla_breached":
      return changes.deadline === "response"
        ? ["recorded a missed first-response deadline"]
        : ["recorded a missed resolution deadline"];
  }
}

/** Who did it; events without an actor come from the system (SLA check). */
export function actorLabel(event: TicketEvent, label: (user: UserRef) => string): string {
  if (event.actor) return label(event.actor);
  return event.action === "ticket.sla_breached" ? "System" : "Someone";
}
