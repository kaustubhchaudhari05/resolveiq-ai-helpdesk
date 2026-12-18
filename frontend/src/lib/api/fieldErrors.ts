import { ApiError } from "./client.ts";
import { isRecord } from "./validate.ts";

/**
 * Field messages from a 422 VALIDATION_ERROR, keyed by the last part of the
 * field path ("body.title" → "title"). Empty for any other error.
 */
export function fieldErrorsOf(error: unknown): Record<string, string> {
  if (!(error instanceof ApiError) || error.code !== "VALIDATION_ERROR") return {};
  const details = error.details;
  if (!isRecord(details) || !Array.isArray(details.fields)) return {};
  const result: Record<string, string> = {};
  for (const item of details.fields) {
    if (!isRecord(item) || typeof item.field !== "string" || typeof item.message !== "string") {
      continue;
    }
    const name = item.field.split(".").pop() ?? item.field;
    result[name] ??= item.message;
  }
  return result;
}
