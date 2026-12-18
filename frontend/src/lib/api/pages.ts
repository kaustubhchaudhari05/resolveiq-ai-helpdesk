import type { Page } from "../../types/ticket.ts";

/** Largest page size the API accepts. */
export const MAX_PAGE_SIZE = 100;

export interface Collected<T> {
  items: T[];
  total: number;
  /** True when maxPages was reached before every item was loaded. */
  truncated: boolean;
}

/** Loads pages 1, 2, … until every item is in, the server runs dry, or maxPages is reached. */
export async function collectPages<T>(
  loadPage: (page: number) => Promise<Page<T>>,
  maxPages: number,
): Promise<Collected<T>> {
  const items: T[] = [];
  let total = 0;
  for (let page = 1; page <= maxPages; page += 1) {
    const result = await loadPage(page);
    items.push(...result.items);
    total = result.total;
    if (result.items.length === 0 || items.length >= total) {
      return { items, total, truncated: false };
    }
  }
  return { items, total, truncated: items.length < total };
}
