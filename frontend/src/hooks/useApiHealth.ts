import { useCallback, useEffect, useState } from "react";

import { getHealth } from "../services/healthService.ts";

export type ApiHealthState =
  | { status: "loading" }
  | { status: "ok" }
  | { status: "degraded"; unavailable: string[] }
  | { status: "unreachable"; message: string };

export function useApiHealth(): { state: ApiHealthState; refresh: () => void } {
  const [state, setState] = useState<ApiHealthState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    getHealth(controller.signal).then(
      (health) => {
        const unavailable = Object.entries(health.checks)
          .filter(([, check]) => check !== "ok")
          .map(([name]) => name);
        setState(
          health.status === "ok" && unavailable.length === 0
            ? { status: "ok" }
            : { status: "degraded", unavailable },
        );
      },
      (error: unknown) => {
        if (controller.signal.aborted) return;
        const message = error instanceof Error ? error.message : "Unknown error";
        setState({ status: "unreachable", message });
      },
    );
    return () => {
      controller.abort();
    };
  }, [attempt]);

  const refresh = useCallback(() => {
    setState({ status: "loading" });
    setAttempt((value) => value + 1);
  }, []);

  return { state, refresh };
}
