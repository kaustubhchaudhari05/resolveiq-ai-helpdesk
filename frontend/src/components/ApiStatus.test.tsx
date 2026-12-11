import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../lib/api/client.ts";
import { getHealth } from "../services/healthService.ts";
import { ApiStatus } from "./ApiStatus.tsx";

vi.mock("../services/healthService.ts", () => ({ getHealth: vi.fn() }));
const getHealthMock = vi.mocked(getHealth);

describe("ApiStatus", () => {
  beforeEach(() => {
    getHealthMock.mockReset();
  });

  it("shows a loading state, then online", async () => {
    getHealthMock.mockResolvedValue({ status: "ok", checks: { database: "ok", redis: "ok" } });

    render(<ApiStatus />);

    expect(screen.getByRole("status")).toHaveTextContent("Checking API…");
    expect(await screen.findByText("API online")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("names unavailable dependencies when degraded", async () => {
    getHealthMock.mockResolvedValue({
      status: "error",
      checks: { database: "ok", redis: "unavailable" },
    });

    render(<ApiStatus />);

    expect(await screen.findByText("API degraded")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Unavailable: redis");
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("shows unreachable and retries on request", async () => {
    getHealthMock
      .mockRejectedValueOnce(new ApiError(0, "NETWORK_ERROR", "Cannot reach the server."))
      .mockResolvedValueOnce({ status: "ok", checks: { database: "ok", redis: "ok" } });

    render(<ApiStatus />);

    expect(await screen.findByText("API unreachable")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Cannot reach the server.");

    await userEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByText("API online")).toBeInTheDocument();
    expect(getHealthMock).toHaveBeenCalledTimes(2);
  });
});
