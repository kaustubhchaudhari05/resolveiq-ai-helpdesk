import { describe, expect, it } from "vitest";

import { EMPTY_NEW_TICKET, toCreateInput, validateNewTicket } from "./ticketForm.ts";

const VALID = { ...EMPTY_NEW_TICKET, title: "Laptop broken", description: "Screen is black." };

describe("validateNewTicket", () => {
  it("accepts a valid ticket", () => {
    expect(validateNewTicket(VALID)).toEqual({});
  });

  it("requires title and description after trimming", () => {
    expect(validateNewTicket({ ...VALID, title: "   ", description: "\n" })).toEqual({
      title: "Title is required.",
      description: "Description is required.",
    });
  });

  it("enforces the backend's maximum lengths", () => {
    const errors = validateNewTicket({
      ...VALID,
      title: "x".repeat(201),
      description: "x".repeat(10_001),
      affectedService: "x".repeat(201),
    });
    expect(errors).toEqual({
      title: "Title must be at most 200 characters.",
      description: "Description must be at most 10,000 characters.",
      affectedService: "Affected service must be at most 200 characters.",
    });
  });

  it("counts length after trimming", () => {
    expect(validateNewTicket({ ...VALID, title: ` ${"x".repeat(200)} ` })).toEqual({});
  });
});

describe("toCreateInput", () => {
  it("trims text and leaves out empty optional fields", () => {
    const values = { ...VALID, title: "  Laptop broken ", affectedService: " " };
    expect(toCreateInput(values, false)).toEqual({
      title: "Laptop broken",
      description: "Screen is black.",
    });
  });

  it("sends priority only for staff", () => {
    const values = { ...VALID, priority: "HIGH" as const, category: "HARDWARE" as const };
    expect(toCreateInput(values, false)).not.toHaveProperty("priority");
    expect(toCreateInput(values, true)).toMatchObject({ priority: "HIGH", category: "HARDWARE" });
  });
});
