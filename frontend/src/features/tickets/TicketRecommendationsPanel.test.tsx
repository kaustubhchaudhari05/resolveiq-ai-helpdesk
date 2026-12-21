import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../lib/api/client.ts";
import { getRecommendations, getTicketAnalysis } from "../../services/aiService.ts";
import { listAllMembers } from "../../services/memberService.ts";
import { getTicket, listComments, updateTicket } from "../../services/ticketService.ts";
import { DOC_ID, makeCitation } from "../../test/knowledgeFixtures.ts";
import { renderTicketRoutes } from "../../test/renderTicketRoutes.tsx";
import { makeTicket, MEMBERS, ORG_ID, pageOf } from "../../test/ticketFixtures.ts";
import type { TicketRecommendation } from "../../types/ai.ts";
import { NO_STEPS_MESSAGES } from "./TicketRecommendationsPanel.tsx";

vi.mock("../../services/ticketService.ts", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../services/ticketService.ts")>()),
  getTicket: vi.fn(),
  updateTicket: vi.fn(),
  listComments: vi.fn(),
  addComment: vi.fn(),
  getTicketHistory: vi.fn(),
}));
vi.mock("../../services/memberService.ts", () => ({ listAllMembers: vi.fn() }));
vi.mock("../../services/aiService.ts", () => ({
  getTicketAnalysis: vi.fn(),
  requestTicketAnalysis: vi.fn(),
  applySuggestions: vi.fn(),
  getRecommendations: vi.fn(),
}));

function recommendation(overrides: Partial<TicketRecommendation> = {}): TicketRecommendation {
  return {
    status: "ANSWERED",
    steps: [
      { text: "Ask the employee to open the self-service portal [1]", citations: [1] },
      { text: "Choose Reset token [1]", citations: [1] },
    ],
    citations: [makeCitation()],
    aiGenerated: true,
    provider: "ollama",
    model: "qwen3.5:4b-q4_K_M",
    ...overrides,
  };
}

beforeEach(() => {
  vi.mocked(getTicket).mockResolvedValue(makeTicket());
  vi.mocked(listComments).mockResolvedValue(pageOf([]));
  vi.mocked(listAllMembers).mockResolvedValue(MEMBERS);
  vi.mocked(getTicketAnalysis).mockResolvedValue(null);
});

async function findPanel() {
  return within(await screen.findByRole("region", { name: "Resolution steps" }));
}

describe("TicketRecommendationsPanel", () => {
  it("fetches nothing until asked", async () => {
    renderTicketRoutes("/tickets/42");
    const panel = await findPanel();

    expect(panel.getByRole("button", { name: "Suggest resolution steps" })).toBeEnabled();
    expect(getRecommendations).not.toHaveBeenCalled();
  });

  it("shows AI steps with their sources", async () => {
    vi.mocked(getRecommendations).mockResolvedValue(recommendation());
    renderTicketRoutes("/tickets/42");
    const panel = await findPanel();

    await userEvent.click(panel.getByRole("button", { name: "Suggest resolution steps" }));

    expect(await panel.findByText("AI-generated · check the sources")).toBeInTheDocument();
    const steps = within(panel.getAllByRole("list")[0] as HTMLElement).getAllByRole("listitem");
    expect(steps.map((item) => item.textContent)).toEqual([
      "Ask the employee to open the self-service portal [1]",
      "Choose Reset token [1]",
    ]);
    expect(panel.getByRole("link", { name: "VPN token reset" })).toHaveAttribute(
      "href",
      `/knowledge/${DOC_ID}`,
    );
    expect(panel.getByRole("button", { name: "Suggest again" })).toBeInTheDocument();
    expect(getRecommendations).toHaveBeenCalledWith(ORG_ID, 42);
  });

  it.each(["NOT_FOUND", "NOT_SUPPORTED"] as const)(
    "explains %s without the AI label",
    async (status) => {
      vi.mocked(getRecommendations).mockResolvedValue(
        recommendation({ status, steps: [], citations: [], aiGenerated: false, model: null }),
      );
      renderTicketRoutes("/tickets/42");
      const panel = await findPanel();

      await userEvent.click(panel.getByRole("button", { name: "Suggest resolution steps" }));

      expect(await panel.findByText(NO_STEPS_MESSAGES[status])).toBeInTheDocument();
      expect(panel.queryByText(/AI-generated/)).not.toBeInTheDocument();
    },
  );

  it("shows that it is working, then the error", async () => {
    let fail: (error: unknown) => void = () => undefined;
    vi.mocked(getRecommendations).mockReturnValue(
      new Promise((_resolve, reject) => {
        fail = reject;
      }),
    );
    renderTicketRoutes("/tickets/42");
    const panel = await findPanel();

    await userEvent.click(panel.getByRole("button", { name: "Suggest resolution steps" }));
    expect(panel.getByRole("button", { name: "Suggesting…" })).toBeDisabled();
    expect(panel.getByText(/can take up to a minute/)).toBeInTheDocument();

    fail(new ApiError(503, "AI_UNAVAILABLE", "The assistant is not available right now."));

    expect(await panel.findByRole("alert")).toHaveTextContent("not available right now");
    expect(panel.getByRole("button", { name: "Suggest resolution steps" })).toBeEnabled();
  });

  it("notes when the ticket changed after the steps were suggested", async () => {
    vi.mocked(getRecommendations).mockResolvedValue(recommendation());
    vi.mocked(updateTicket).mockResolvedValue(
      makeTicket({ priority: "HIGH", updatedAt: "2026-12-18T10:00:00Z" }),
    );
    renderTicketRoutes("/tickets/42");
    const panel = await findPanel();
    await userEvent.click(panel.getByRole("button", { name: "Suggest resolution steps" }));
    await panel.findByText("Choose Reset token [1]");

    const fields = within(screen.getByRole("form", { name: "Ticket details" }));
    await userEvent.selectOptions(fields.getByLabelText("Priority"), "HIGH");
    await userEvent.click(fields.getByRole("button", { name: "Save details" }));

    expect(
      await panel.findByText("The ticket changed after these steps were suggested."),
    ).toBeInTheDocument();
  });

  it("is not shown to employees", async () => {
    renderTicketRoutes("/tickets/42", "EMPLOYEE");

    await screen.findByRole("heading", { name: /VPN drops every hour/ });
    expect(screen.queryByRole("region", { name: "Resolution steps" })).not.toBeInTheDocument();
  });
});
