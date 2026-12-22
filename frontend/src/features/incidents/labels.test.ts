import { describe, expect, it } from "vitest";

import { incidentName, parseTicketNumbers } from "./labels.ts";

describe("incident labels", () => {
  it("names incidents", () => {
    expect(incidentName(7)).toBe("INC-7");
  });

  it.each([
    ["12, 15", [12, 15]],
    ["#12 #15 12", [12, 15]],
    ["  3 ", [3]],
    ["", null],
    ["12, abc", null],
    ["0", null],
    ["2147483648", null],
  ])("parses %j as %j", (text, expected) => {
    expect(parseTicketNumbers(text)).toEqual(expected);
  });
});
