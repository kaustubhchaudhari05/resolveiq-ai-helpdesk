import { describe, expect, it } from "vitest";

import { formatDateTime, transitionLabel, userLabel } from "./labels.ts";

describe("transitionLabel", () => {
  it.each([
    ["OPEN", "IN_PROGRESS", true, "Start work"],
    ["RESOLVED", "IN_PROGRESS", false, "Reopen"],
    ["WAITING_FOR_EMPLOYEE", "IN_PROGRESS", false, "Resume work"],
    ["IN_PROGRESS", "OPEN", true, "Move back to open"],
    ["IN_PROGRESS", "WAITING_FOR_EMPLOYEE", true, "Wait for employee"],
    ["IN_PROGRESS", "RESOLVED", true, "Resolve"],
    ["OPEN", "CLOSED", false, "Withdraw"],
    ["OPEN", "CLOSED", true, "Close"],
    ["RESOLVED", "CLOSED", false, "Close"],
  ] as const)("%s → %s (staff: %s) is %j", (from, to, isStaff, label) => {
    expect(transitionLabel(from, to, isStaff)).toBe(label);
  });
});

describe("userLabel", () => {
  it("prefers the username, then the email", () => {
    expect(userLabel({ id: "1", username: "sam", email: "s@x.test" })).toBe("sam");
    expect(userLabel({ id: "1", username: null, email: "s@x.test" })).toBe("s@x.test");
    expect(userLabel({ id: "1", username: null, email: null })).toBe("Unknown user");
    expect(userLabel(null)).toBe("Unassigned");
  });
});

describe("formatDateTime", () => {
  it("leaves an unparseable value as it is", () => {
    expect(formatDateTime("not a date")).toBe("not a date");
  });
});
