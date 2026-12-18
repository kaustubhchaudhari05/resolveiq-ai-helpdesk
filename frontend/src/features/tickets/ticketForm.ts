import {
  AFFECTED_SERVICE_MAX_LENGTH,
  TEXT_MAX_LENGTH,
  TITLE_MAX_LENGTH,
  type CreateTicketInput,
  type TicketCategory,
  type TicketPriority,
} from "../../types/ticket.ts";

export interface NewTicketValues {
  title: string;
  description: string;
  category: TicketCategory | "";
  affectedService: string;
  priority: TicketPriority;
}

export const EMPTY_NEW_TICKET: NewTicketValues = {
  title: "",
  description: "",
  category: "",
  affectedService: "",
  priority: "MEDIUM",
};

export type NewTicketErrors = Partial<Record<keyof NewTicketValues, string>>;

/** Mirrors the backend rules: text is trimmed, then must be 1..max characters. */
export function checkText(
  label: string,
  value: string,
  max: number,
  required: boolean,
): string | undefined {
  const length = value.trim().length;
  if (length === 0) return required ? `${label} is required.` : undefined;
  if (length > max) return `${label} must be at most ${max.toLocaleString("en")} characters.`;
  return undefined;
}

export function validateNewTicket(values: NewTicketValues): NewTicketErrors {
  const errors: NewTicketErrors = {};
  const title = checkText("Title", values.title, TITLE_MAX_LENGTH, true);
  const description = checkText("Description", values.description, TEXT_MAX_LENGTH, true);
  const affectedService = checkText(
    "Affected service",
    values.affectedService,
    AFFECTED_SERVICE_MAX_LENGTH,
    false,
  );
  if (title) errors.title = title;
  if (description) errors.description = description;
  if (affectedService) errors.affectedService = affectedService;
  return errors;
}

/** The POST body; priority only for staff (others may not set it). */
export function toCreateInput(values: NewTicketValues, isStaff: boolean): CreateTicketInput {
  const input: CreateTicketInput = {
    title: values.title.trim(),
    description: values.description.trim(),
  };
  if (values.category !== "") input.category = values.category;
  const service = values.affectedService.trim();
  if (service !== "") input.affectedService = service;
  if (isStaff) input.priority = values.priority;
  return input;
}
