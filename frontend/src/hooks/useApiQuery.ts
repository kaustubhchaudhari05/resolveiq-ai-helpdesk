import { useCallback, useEffect, useEffectEvent, useState } from "react";

import { ApiError } from "../lib/api/client.ts";

export type QueryState<T> =
  | { status: "loading" }
  | { status: "loaded"; data: T }
  | { status: "error"; error: unknown; message: string };

export interface ApiQuery<T> {
  state: QueryState<T>;
  /** True while a reload runs; the previous result stays visible meanwhile. */
  refreshing: boolean;
  reload: () => void;
  /** Replaces the loaded data, e.g. with the server's answer to an update. */
  replace: (data: T) => void;
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong.";
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

interface Stored<T> {
  key: string;
  attempt: number;
  value: QueryState<T>;
}

/**
 * Loads data for `key` (null = nothing to load) and reloads when the key changes.
 * A result belongs to the key it was loaded for: after the key changes the old
 * result is not shown, so a list never displays another organization's data.
 */
export function useApiQuery<T>(
  key: string | null,
  load: (signal: AbortSignal) => Promise<T>,
): ApiQuery<T> {
  const [attempt, setAttempt] = useState(0);
  const [stored, setStored] = useState<Stored<T> | null>(null);
  const runLoad = useEffectEvent(load);

  useEffect(() => {
    if (key === null) return;
    const controller = new AbortController();
    runLoad(controller.signal).then(
      (data) => {
        setStored({ key, attempt, value: { status: "loaded", data } });
      },
      (error: unknown) => {
        if (controller.signal.aborted) return;
        const value: QueryState<T> = { status: "error", error, message: errorMessage(error) };
        setStored({ key, attempt, value });
      },
    );
    return () => {
      controller.abort();
    };
  }, [key, attempt]);

  const reload = useCallback(() => {
    setAttempt((value) => value + 1);
  }, []);

  const replace = useCallback(
    (data: T) => {
      if (key !== null) setStored({ key, attempt, value: { status: "loaded", data } });
    },
    [key, attempt],
  );

  const current = stored !== null && stored.key === key ? stored : null;
  return {
    state: current?.value ?? { status: "loading" },
    refreshing: current !== null && current.attempt !== attempt,
    reload,
    replace,
  };
}
