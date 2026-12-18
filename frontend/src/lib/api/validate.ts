/** Small guards for checking the shape of API responses before use. */

import { ApiError } from "./client.ts";

export function invalidResponse(): ApiError {
  return new ApiError(502, "INVALID_RESPONSE", "The server sent an unexpected response.");
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

export function isOneOf<T extends string>(values: readonly T[], value: unknown): value is T {
  return typeof value === "string" && (values as readonly string[]).includes(value);
}

export function isArrayOf<T>(value: unknown, guard: (item: unknown) => item is T): value is T[] {
  return Array.isArray(value) && value.every(guard);
}

/** Checks the {items, total, page, pageSize} envelope of a list endpoint. */
export function isPageOf<T>(
  value: unknown,
  guard: (item: unknown) => item is T,
): value is { items: T[]; total: number; page: number; pageSize: number } {
  return (
    isRecord(value) &&
    isArrayOf(value.items, guard) &&
    typeof value.total === "number" &&
    typeof value.page === "number" &&
    typeof value.pageSize === "number"
  );
}
