import { useCallback, useRef, useState } from "react";

import { errorMessage } from "./useApiQuery.ts";

export interface Action {
  busy: boolean;
  error: unknown;
  /** User-safe message of the last failure, or null. */
  message: string | null;
  /** Runs `action` unless one is already running; `onSuccess` gets its result. */
  run: <T>(action: () => Promise<T>, onSuccess: (result: T) => void) => void;
  reset: () => void;
}

/** Busy/error state for a button or form that sends a change to the API. */
export function useAction(): Action {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  // A ref, not state: two quick clicks in one render must not both start.
  const busyRef = useRef(false);

  const run = useCallback(<T,>(action: () => Promise<T>, onSuccess: (result: T) => void) => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError(null);
    action().then(
      (result) => {
        busyRef.current = false;
        setBusy(false);
        onSuccess(result);
      },
      (failure: unknown) => {
        busyRef.current = false;
        setBusy(false);
        setError(failure);
      },
    );
  }, []);

  const reset = useCallback(() => {
    setError(null);
  }, []);

  return { busy, error, message: error === null ? null : errorMessage(error), run, reset };
}
