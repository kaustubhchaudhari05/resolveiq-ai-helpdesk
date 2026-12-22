import type { SlaFilter, TicketSummary } from "../../types/ticket.ts";
import { formatDateTime } from "./labels.ts";

/** Same window as the backend's "due soon" filter (tickets/sla.py). */
export const DUE_SOON_MS = 2 * 60 * 60 * 1000;

export const SLA_FILTER_LABELS: Record<SlaFilter, string> = {
  breached: "Overdue",
  due_soon: "Due soon",
};

export type SlaFlag = "overdue" | "due_soon" | "paused";

export const SLA_FLAG_LABELS: Record<SlaFlag, string> = {
  overdue: "Overdue",
  due_soon: "Due soon",
  paused: "Paused",
};

function isDone(ticket: TicketSummary): boolean {
  return ticket.status === "RESOLVED" || ticket.status === "CLOSED";
}

function time(iso: string): number {
  return new Date(iso).getTime();
}

/** The next deadline still to meet (first response while unanswered, else resolution). */
function nextDeadline(ticket: TicketSummary): number {
  const { sla } = ticket;
  const resolution = time(sla.resolutionDueAt);
  return sla.firstRespondedAt === null
    ? Math.min(time(sla.firstResponseDueAt), resolution)
    : resolution;
}

/**
 * A short marker for the ticket list; null when nothing needs attention. A
 * deadline that passed counts as overdue before the scheduled check marks it.
 */
export function slaFlag(ticket: TicketSummary, now: number): SlaFlag | null {
  if (isDone(ticket)) return null;
  const { sla } = ticket;
  if (sla.responseBreached || sla.resolutionBreached) return "overdue";
  if (sla.pausedAt !== null) return "paused";
  const left = nextDeadline(ticket) - now;
  if (left <= 0) return "overdue";
  return left <= DUE_SOON_MS ? "due_soon" : null;
}

/** "45 min", "5 h", "3 days" (rounded down; at least 1 min). */
export function formatDuration(ms: number): string {
  const minutes = Math.max(1, Math.floor(ms / 60_000));
  if (minutes < 60) return `${String(minutes)} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${String(hours)} h`;
  return `${String(Math.floor(hours / 24))} days`;
}

export type SlaTone = "ok" | "warning" | "danger" | "muted";

export interface SlaLine {
  label: string;
  text: string;
  tone: SlaTone;
}

function overdue(iso: string): string {
  return `Overdue (was due ${formatDateTime(iso)})`;
}

function upcoming(iso: string, now: number): string {
  return `Due ${formatDateTime(iso)} (in ${formatDuration(time(iso) - now)})`;
}

function dueTone(iso: string, now: number): SlaTone {
  return time(iso) - now <= DUE_SOON_MS ? "warning" : "ok";
}

function firstResponseLine(ticket: TicketSummary, now: number): SlaLine {
  const { sla } = ticket;
  const label = "First response";
  if (sla.firstRespondedAt !== null) {
    const at = formatDateTime(sla.firstRespondedAt);
    return sla.responseBreached
      ? { label, text: `${at}, after the deadline`, tone: "danger" }
      : { label, text: at, tone: "ok" };
  }
  if (isDone(ticket)) return { label, text: "None before the ticket was closed", tone: "muted" };
  if (sla.responseBreached || time(sla.firstResponseDueAt) <= now) {
    return { label, text: overdue(sla.firstResponseDueAt), tone: "danger" };
  }
  return {
    label,
    text: upcoming(sla.firstResponseDueAt, now),
    tone: dueTone(sla.firstResponseDueAt, now),
  };
}

function resolutionLine(ticket: TicketSummary, now: number): SlaLine {
  const { sla } = ticket;
  const label = "Resolution";
  if (isDone(ticket)) {
    return sla.resolutionBreached
      ? { label, text: "Missed the deadline", tone: "danger" }
      : { label, text: "Within the deadline", tone: "ok" };
  }
  if (sla.resolutionBreached || (sla.pausedAt === null && time(sla.resolutionDueAt) <= now)) {
    return { label, text: overdue(sla.resolutionDueAt), tone: "danger" };
  }
  if (sla.pausedAt !== null) {
    return {
      label,
      text: `Paused while waiting for the employee (since ${formatDateTime(sla.pausedAt)})`,
      tone: "muted",
    };
  }
  return {
    label,
    text: upcoming(sla.resolutionDueAt, now),
    tone: dueTone(sla.resolutionDueAt, now),
  };
}

/** The two SLA lines of the ticket page. */
export function slaLines(ticket: TicketSummary, now: number): SlaLine[] {
  return [firstResponseLine(ticket, now), resolutionLine(ticket, now)];
}
