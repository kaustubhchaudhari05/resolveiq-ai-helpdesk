import { describe, expect, it } from "vitest";

import { makeEvent, SAM, SAM_ID } from "../../test/ticketFixtures.ts";
import { actorLabel, describeEvent } from "./history.ts";
import { userLabel } from "./labels.ts";

const nameOf = (id: string) => (id === SAM_ID ? "sam.agent" : null);

describe("describeEvent", () => {
  it("describes creation", () => {
    expect(describeEvent(makeEvent(), nameOf)).toEqual(["created the ticket"]);
  });

  it("describes a status change with labels", () => {
    const event = makeEvent({
      action: "ticket.status_changed",
      changes: { status: { from: "OPEN", to: "IN_PROGRESS" } },
    });
    expect(describeEvent(event, nameOf)).toEqual(["changed status from Open to In progress"]);
  });

  it("names a known assignee", () => {
    const event = makeEvent({
      action: "ticket.assignee_changed",
      changes: { assigneeId: { from: null, to: SAM_ID } },
    });
    expect(describeEvent(event, nameOf)).toEqual(["assigned the ticket to sam.agent"]);
  });

  it("does not invent a name for an unknown assignee", () => {
    const event = makeEvent({
      action: "ticket.assignee_changed",
      changes: { assigneeId: { from: null, to: "someone-else" } },
    });
    expect(describeEvent(event, nameOf)).toEqual(["changed the assignee"]);
  });

  it("describes unassigning", () => {
    const event = makeEvent({
      action: "ticket.assignee_changed",
      changes: { assigneeId: { from: SAM_ID, to: null } },
    });
    expect(describeEvent(event, nameOf)).toEqual(["unassigned the ticket"]);
  });

  it("lists every field of an update; text only as edited", () => {
    const event = makeEvent({
      action: "ticket.updated",
      changes: {
        title: { changed: true },
        affectedService: { changed: true },
        priority: { from: "LOW", to: "CRITICAL" },
        category: { from: null, to: "EMAIL" },
      },
    });
    expect(describeEvent(event, nameOf)).toEqual([
      "edited the title",
      "edited the affected service",
      "changed priority from Low to Critical",
      "changed category from none to Email",
    ]);
  });

  it("marks changes that came from AI suggestions", () => {
    const event = makeEvent({
      action: "ticket.ai_suggestion_applied",
      changes: {
        analysisId: "a1",
        affectedService: { changed: true },
        priority: { from: "MEDIUM", to: "HIGH" },
        category: { from: null, to: "EMAIL" },
      },
    });
    expect(describeEvent(event, nameOf)).toEqual([
      "applied AI suggestions",
      "set the affected service",
      "changed priority from Medium to High",
      "changed category from none to Email",
    ]);
  });

  it("copes with unexpected change data", () => {
    const event = makeEvent({ action: "ticket.status_changed", changes: { status: "weird" } });
    expect(describeEvent(event, nameOf)).toEqual(["changed the status"]);
    const update = makeEvent({ action: "ticket.updated", changes: {} });
    expect(describeEvent(update, nameOf)).toEqual(["updated the ticket"]);
  });
});

describe("missed SLA deadlines", () => {
  it("describes the deadline", () => {
    const missed = (deadline: string) =>
      describeEvent(
        makeEvent({ action: "ticket.sla_breached", actor: null, changes: { deadline } }),
        nameOf,
      );
    expect(missed("response")).toEqual(["recorded a missed first-response deadline"]);
    expect(missed("resolution")).toEqual(["recorded a missed resolution deadline"]);
  });

  it("names the system as the actor", () => {
    const system = makeEvent({ action: "ticket.sla_breached", actor: null });
    expect(actorLabel(system, userLabel)).toBe("System");
    expect(actorLabel(makeEvent({ actor: null }), userLabel)).toBe("Someone");
    expect(actorLabel(makeEvent({ actor: SAM }), userLabel)).toBe("sam.agent");
  });
});

describe("incident links", () => {
  it("describes linking and unlinking", () => {
    const changed = (from: number | null, to: number | null) =>
      describeEvent(
        makeEvent({
          action: "ticket.incident_changed",
          changes: { incidentNumber: { from, to } },
        }),
        nameOf,
      );
    expect(changed(null, 3)).toEqual(["linked the ticket to incident INC-3"]);
    expect(changed(3, null)).toEqual(["removed the ticket from incident INC-3"]);
  });
});
