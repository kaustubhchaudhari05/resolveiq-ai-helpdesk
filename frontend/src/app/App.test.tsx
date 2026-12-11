import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { App } from "./App.tsx";

vi.mock("../services/healthService.ts", () => ({
  getHealth: vi.fn(() => Promise.resolve({ status: "ok", checks: { database: "ok" } })),
}));

describe("App", () => {
  it("renders the header, skip link, and main content", async () => {
    render(<App />);

    expect(screen.getByRole("banner")).toHaveTextContent("ResolveIQ");
    expect(screen.getByRole("link", { name: "Skip to content" })).toHaveAttribute("href", "#main");
    expect(screen.getByRole("heading", { level: 1, name: "IT helpdesk" })).toBeInTheDocument();
    expect(await screen.findByText("API online")).toBeInTheDocument();
  });
});
