import { apiRequest } from "../lib/api/client.ts";
import { MAX_PAGE_SIZE, collectPages } from "../lib/api/pages.ts";
import {
  invalidResponse,
  isNullableString,
  isOneOf,
  isPageOf,
  isRecord,
} from "../lib/api/validate.ts";
import { ORG_ROLES } from "../types/me.ts";
import type { Member, Page } from "../types/ticket.ts";

/** Stops runaway paging if the server misreports the total. */
const MAX_MEMBER_PAGES = 50;

function isMember(value: unknown): value is Member {
  return (
    isRecord(value) &&
    typeof value.membershipId === "string" &&
    typeof value.userId === "string" &&
    isNullableString(value.username) &&
    isNullableString(value.email) &&
    isOneOf(ORG_ROLES, value.role)
  );
}

function isMemberPage(value: unknown): value is Page<Member> {
  return isPageOf(value, isMember);
}

/** Every member (GET /organization/members, all pages). Needs membership:read. */
export async function listAllMembers(
  organizationId: string,
  signal?: AbortSignal,
): Promise<Member[]> {
  const collected = await collectPages(async (page) => {
    const params = new URLSearchParams({ page: String(page), pageSize: String(MAX_PAGE_SIZE) });
    const data = await apiRequest<unknown>(
      `/organization/members?${params.toString()}`,
      signal ? { organizationId, signal } : { organizationId },
    );
    if (!isMemberPage(data)) throw invalidResponse();
    return data;
  }, MAX_MEMBER_PAGES);
  return collected.items;
}
