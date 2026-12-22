import { describe, expect, it } from "vitest";

import { makeSla, makeTicket } from "../../test/ticketFixtures.ts";
import type { TicketSla, TicketStatus } from "../../types/ticket.ts";
import { formatDuration, slaFlag, slaLines } from "./sla.ts";

const NOW = Date.parse("2026-12-22T12:00:00Z");
const HOUR = 60 * 60 * 1000;

function at(offsetMs: number): string {
  return new Date(NOW + offsetMs).toISOString();
}

function ticket(sla: Partial<TicketSla>, status: TicketStatus = "IN_PROGRESS") {
  return makeTicket({ status, sla: makeSla(sla) });
}

describe("slaFlag", () => {
  it("is empty while every deadline is far away", () => {
    expect(slaFlag(ticket({}), NOW)).toBeNull();
  });

  it("marks breached tickets as overdue", () => {
    expect(slaFlag(ticket({ responseBreached: true }), NOW)).toBe("overdue");
    expect(slaFlag(ticket({ resolutionBreached: true }), NOW)).toBe("overdue");
  });

  it("marks a passed deadline before the check does", () => {
    expect(slaFlag(ticket({ firstResponseDueAt: at(-60_000) }), NOW)).toBe("overdue");
  });

  it("marks a deadline within two hours as due soon", () => {
    expect(slaFlag(ticket({ firstResponseDueAt: at(HOUR) }), NOW)).toBe("due_soon");
    expect(slaFlag(ticket({ firstResponseDueAt: at(3 * HOUR) }), NOW)).toBeNull();
  });

  it("ignores the response deadline once answered", () => {
    const answered = ticket({ firstResponseDueAt: at(-HOUR), firstRespondedAt: at(-2 * HOUR) });
    expect(slaFlag(answered, NOW)).toBeNull();
  });

  it("shows a waiting ticket as paused", () => {
    expect(slaFlag(ticket({ pausedAt: at(-HOUR), resolutionDueAt: at(-HOUR) }), NOW)).toBe(
      "paused",
    );
  });

  it("shows nothing for resolved and closed tickets", () => {
    expect(slaFlag(ticket({ resolutionBreached: true }, "RESOLVED"), NOW)).toBeNull();
    expect(slaFlag(ticket({ responseBreached: true }, "CLOSED"), NOW)).toBeNull();
  });
});

describe("formatDuration", () => {
  it.each([
    [0, "1 min"],
    [45 * 60_000, "45 min"],
    [5 * HOUR + 59 * 60_000, "5 h"],
    [47 * HOUR, "47 h"],
    [72 * HOUR, "3 days"],
  ])("formats %d ms as %s", (ms, text) => {
    expect(formatDuration(ms)).toBe(text);
  });
});

describe("slaLines", () => {
  const texts = (sla: Partial<TicketSla>, status: TicketStatus = "IN_PROGRESS") =>
    slaLines(ticket(sla, status), NOW).map((line) => [line.label, line.tone, line.text]);

  it("shows upcoming deadlines with the time left", () => {
    const [response, resolution] = texts({
      firstResponseDueAt: at(HOUR),
      resolutionDueAt: at(30 * HOUR),
    });
    expect(response?.slice(0, 2)).toEqual(["First response", "warning"]);
    expect(response?.[2]).toMatch(/^Due .*\(in 1 h\)$/);
    expect(resolution?.slice(0, 2)).toEqual(["Resolution", "ok"]);
    expect(resolution?.[2]).toMatch(/\(in 30 h\)$/);
  });

  it("shows overdue deadlines", () => {
    const [response, resolution] = texts({ responseBreached: true, resolutionDueAt: at(-HOUR) });
    expect(response?.[1]).toBe("danger");
    expect(response?.[2]).toMatch(/^Overdue \(was due /);
    expect(resolution?.[1]).toBe("danger");
  });

  it("shows a late response and a paused resolution clock", () => {
    const [response, resolution] = texts({
      firstRespondedAt: at(-HOUR),
      responseBreached: true,
      pausedAt: at(-HOUR),
    });
    expect(response?.[2]).toMatch(/, after the deadline$/);
    expect(resolution?.[1]).toBe("muted");
    expect(resolution?.[2]).toMatch(/^Paused while waiting for the employee/);
  });

  it("says whether a resolved ticket met its deadline", () => {
    expect(texts({ firstRespondedAt: at(-HOUR) }, "RESOLVED")[1]).toEqual([
      "Resolution",
      "ok",
      "Within the deadline",
    ]);
    expect(texts({ resolutionBreached: true }, "CLOSED")).toEqual([
      ["First response", "muted", "None before the ticket was closed"],
      ["Resolution", "danger", "Missed the deadline"],
    ]);
  });
});
