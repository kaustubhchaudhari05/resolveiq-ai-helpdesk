import { describe, expect, it } from "vitest";

import { makeNotification } from "../../test/notificationFixtures.ts";
import { describeNotification, unreadBadge } from "./notificationText.ts";

describe("describeNotification", () => {
  it("names who did what on which ticket", () => {
    expect(describeNotification(makeNotification())).toBe("sam.agent moved #42 to Resolved");
    expect(describeNotification(makeNotification({ kind: "ticket.assigned", data: {} }))).toBe(
      "sam.agent assigned #42 to you",
    );
    expect(
      describeNotification(
        makeNotification({ kind: "ticket.commented", data: { isInternal: false } }),
      ),
    ).toBe("sam.agent commented on #42");
    expect(
      describeNotification(
        makeNotification({ kind: "ticket.commented", data: { isInternal: true } }),
      ),
    ).toBe("sam.agent added an internal note to #42");
  });

  it("describes missed SLA deadlines without an actor", () => {
    const missed = (deadline: string) =>
      describeNotification(
        makeNotification({ kind: "ticket.sla_breached", actor: null, data: { deadline } }),
      );
    expect(missed("response")).toBe("#42 missed its first-response deadline");
    expect(missed("resolution")).toBe("#42 missed its resolution deadline");
  });

  it("copes with a deleted actor and unknown data", () => {
    expect(describeNotification(makeNotification({ actor: null, data: { to: "NOPE" } }))).toBe(
      "Someone changed the status of #42",
    );
  });
});

describe("unreadBadge", () => {
  it("hides zero and caps large counts", () => {
    expect(unreadBadge(0)).toBeNull();
    expect(unreadBadge(7)).toBe("7");
    expect(unreadBadge(100)).toBe("99+");
  });
});
