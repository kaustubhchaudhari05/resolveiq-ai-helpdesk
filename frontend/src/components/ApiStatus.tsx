import { useApiHealth } from "../hooks/useApiHealth.ts";

export function ApiStatus() {
  const { state, refresh } = useApiHealth();

  let label: string;
  let title: string | undefined;
  switch (state.status) {
    case "loading":
      label = "Checking API…";
      break;
    case "ok":
      label = "API online";
      break;
    case "degraded":
      label = "API degraded";
      title = `Unavailable: ${state.unavailable.join(", ")}`;
      break;
    case "unreachable":
      label = "API unreachable";
      title = state.message;
      break;
  }

  return (
    <div className="api-status">
      <span
        role="status"
        aria-live="polite"
        className={`api-status__badge api-status__badge--${state.status}`}
        title={title}
      >
        {label}
        {title ? <span className="visually-hidden"> ({title})</span> : null}
      </span>
      {state.status === "degraded" || state.status === "unreachable" ? (
        <button type="button" className="button button--small" onClick={refresh}>
          Retry
        </button>
      ) : null}
    </div>
  );
}
