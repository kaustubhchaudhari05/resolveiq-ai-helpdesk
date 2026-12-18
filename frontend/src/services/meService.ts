import { apiRequest } from "../lib/api/client.ts";
import { invalidResponse, isNullableString, isOneOf, isRecord } from "../lib/api/validate.ts";
import { ORG_ROLES, type Me, type Membership, type Organization } from "../types/me.ts";

function isMembership(value: unknown): value is Membership {
  return (
    isRecord(value) &&
    typeof value.organizationId === "string" &&
    typeof value.organizationName === "string" &&
    typeof value.organizationSlug === "string" &&
    isOneOf(ORG_ROLES, value.role)
  );
}

function isMe(value: unknown): value is Me {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    isNullableString(value.username) &&
    isNullableString(value.email) &&
    typeof value.isSuperAdmin === "boolean" &&
    Array.isArray(value.memberships) &&
    value.memberships.every(isMembership)
  );
}

function isOrganization(value: unknown): value is Organization {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    typeof value.name === "string" &&
    typeof value.slug === "string" &&
    typeof value.createdAt === "string" &&
    typeof value.updatedAt === "string"
  );
}

/** GET /me: the signed-in user and their memberships. */
export async function getMe(signal?: AbortSignal): Promise<Me> {
  const data = await apiRequest<unknown>("/me", signal ? { signal } : {});
  if (!isMe(data)) throw invalidResponse();
  return data;
}

/** GET /organization for the given organization (sent as X-Organization-Id). */
export async function getCurrentOrganization(
  organizationId: string,
  signal?: AbortSignal,
): Promise<Organization> {
  const data = await apiRequest<unknown>(
    "/organization",
    signal ? { organizationId, signal } : { organizationId },
  );
  if (!isOrganization(data)) throw invalidResponse();
  return data;
}
