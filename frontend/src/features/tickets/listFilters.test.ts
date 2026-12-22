import { describe, expect, it } from "vitest";

import {
  NO_FILTERS,
  TICKET_PAGE_SIZE,
  hasActiveFilters,
  listFiltersToParams,
  parseListFilters,
  toTicketQuery,
} from "./listFilters.ts";

describe("parseListFilters", () => {
  it("returns defaults for an empty URL", () => {
    expect(parseListFilters(new URLSearchParams())).toEqual(NO_FILTERS);
  });

  it("reads valid values", () => {
    const params = new URLSearchParams(
      "status=OPEN&priority=HIGH&category=EMAIL&assignee=me&sla=breached&sort=-priority&page=3",
    );
    expect(parseListFilters(params)).toEqual({
      status: "OPEN",
      priority: "HIGH",
      category: "EMAIL",
      assignee: "me",
      sla: "breached",
      sort: "-priority",
      page: 3,
    });
  });

  it.each([
    ["status=open", "status"],
    ["priority=URGENT", "priority"],
    ["category=PRINTER", "category"],
    ["assignee=someone", "assignee"],
    ["sla=late", "sla"],
  ])("ignores an unknown value (%s)", (query, field) => {
    expect(parseListFilters(new URLSearchParams(query))).toMatchObject({ [field]: null });
  });

  it.each(["0", "-1", "1.5", "abc", "10001", ""])("falls back to page 1 for %j", (page) => {
    expect(parseListFilters(new URLSearchParams({ page })).page).toBe(1);
  });

  it("falls back to the default sort for an unknown one", () => {
    expect(parseListFilters(new URLSearchParams("sort=title")).sort).toBe("-createdAt");
  });
});

describe("listFiltersToParams", () => {
  it("leaves out defaults", () => {
    expect(listFiltersToParams(NO_FILTERS).toString()).toBe("");
  });

  it("round-trips through the URL", () => {
    const filters = {
      ...NO_FILTERS,
      status: "RESOLVED",
      assignee: "none",
      sla: "due_soon",
      sort: "resolutionDueAt",
      page: 2,
    } as const;
    expect(parseListFilters(listFiltersToParams(filters))).toEqual(filters);
  });
});

describe("toTicketQuery", () => {
  it("turns single filters into the API's list form", () => {
    expect(
      toTicketQuery({ ...NO_FILTERS, status: "OPEN", category: "ACCESS", assignee: "me" }),
    ).toEqual({
      page: 1,
      pageSize: TICKET_PAGE_SIZE,
      sort: "-createdAt",
      status: ["OPEN"],
      category: ["ACCESS"],
      assignee: "me",
    });
  });
});

describe("hasActiveFilters", () => {
  it("ignores sort and page", () => {
    expect(hasActiveFilters({ ...NO_FILTERS, sort: "number", page: 4 })).toBe(false);
    expect(hasActiveFilters({ ...NO_FILTERS, priority: "LOW" })).toBe(true);
  });
});
