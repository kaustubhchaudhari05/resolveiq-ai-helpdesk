import { describe, expect, it, vi } from "vitest";

import { ApiError } from "./client.ts";
import { fieldErrorsOf } from "./fieldErrors.ts";
import { collectPages } from "./pages.ts";

describe("fieldErrorsOf", () => {
  it("maps validation details to field names", () => {
    const error = new ApiError(422, "VALIDATION_ERROR", "Invalid input.", null, {
      fields: [
        { field: "body.title", message: "Too long" },
        { field: "body.title", message: "Second message is ignored" },
        { field: "query", message: "Bad" },
        { nonsense: true },
      ],
    });
    expect(fieldErrorsOf(error)).toEqual({ title: "Too long", query: "Bad" });
  });

  it("is empty for other errors", () => {
    expect(fieldErrorsOf(new ApiError(409, "TICKET_CLOSED", "Closed."))).toEqual({});
    expect(fieldErrorsOf(new Error("boom"))).toEqual({});
  });
});

describe("collectPages", () => {
  it("loads pages until the total is reached", async () => {
    const loadPage = vi.fn((page: number) =>
      Promise.resolve({ items: [page * 10, page * 10 + 1], total: 5, page, pageSize: 2 }),
    );

    await expect(collectPages(loadPage, 10)).resolves.toEqual({
      items: [10, 11, 20, 21, 30, 31],
      total: 5,
      truncated: false,
    });
    expect(loadPage).toHaveBeenCalledTimes(3);
  });

  it("stops at maxPages and says so", async () => {
    const loadPage = (page: number) =>
      Promise.resolve({ items: [page], total: 100, page, pageSize: 1 });

    await expect(collectPages(loadPage, 2)).resolves.toEqual({
      items: [1, 2],
      total: 100,
      truncated: true,
    });
  });

  it("stops when a page comes back empty", async () => {
    const loadPage = vi.fn((page: number) =>
      Promise.resolve({ items: page === 1 ? [1] : [], total: 10, page, pageSize: 1 }),
    );

    await expect(collectPages(loadPage, 10)).resolves.toMatchObject({ items: [1] });
    expect(loadPage).toHaveBeenCalledTimes(2);
  });
});
