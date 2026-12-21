import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../../lib/api/client.ts";
import { askKnowledge } from "../../services/knowledgeService.ts";
import { DOC_ID, makeAnswer } from "../../test/knowledgeFixtures.ts";
import { renderKnowledgeRoutes } from "../../test/renderKnowledgeRoutes.tsx";
import { ORG_ID } from "../../test/ticketFixtures.ts";

vi.mock("../../services/knowledgeService.ts", () => ({
  listDocuments: vi.fn(),
  getDocument: vi.fn(),
  uploadDocument: vi.fn(),
  updateDocument: vi.fn(),
  deleteDocument: vi.fn(),
  reindexDocument: vi.fn(),
  askKnowledge: vi.fn(),
}));

async function ask(question: string) {
  await userEvent.type(screen.getByLabelText("Question"), question);
  await userEvent.click(screen.getByRole("button", { name: "Ask" }));
}

describe("AskPage", () => {
  it("shows an AI answer, marked as such, with its sources", async () => {
    vi.mocked(askKnowledge).mockResolvedValue(makeAnswer());
    renderKnowledgeRoutes("/ask", "EMPLOYEE");

    await ask("  How do I reset the VPN token?  ");

    const answer = within(await screen.findByRole("region", { name: "Answer" }));
    expect(answer.getByText("AI-generated · check the sources")).toBeInTheDocument();
    expect(answer.getByText(/choose Reset token \[1\]/)).toBeInTheDocument();
    expect(answer.getByText("You asked: How do I reset the VPN token?")).toBeInTheDocument();
    expect(answer.getByRole("link", { name: "VPN token reset" })).toHaveAttribute(
      "href",
      `/knowledge/${DOC_ID}`,
    );
    expect(answer.getByText(/Open the self-service portal/, { selector: "blockquote" }))
      .toBeInTheDocument();
    expect(askKnowledge).toHaveBeenCalledWith(ORG_ID, "How do I reset the VPN token?");
  });

  it("shows a fixed answer without the AI marking", async () => {
    vi.mocked(askKnowledge).mockResolvedValue(
      makeAnswer({
        status: "NOT_FOUND",
        answer: "The knowledge base does not cover this question.",
        aiGenerated: false,
        provider: null,
        model: null,
        citations: [],
      }),
    );
    renderKnowledgeRoutes("/ask");

    await ask("Holiday policy?");

    const result = within(await screen.findByRole("region", { name: "No answer found" }));
    expect(
      result.getByText("The knowledge base does not cover this question."),
    ).toBeInTheDocument();
    expect(result.getByRole("link", { name: "create a ticket" })).toBeInTheDocument();
    expect(screen.queryByText(/AI-generated/)).not.toBeInTheDocument();
  });

  it("requires a question", async () => {
    renderKnowledgeRoutes("/ask");

    await userEvent.click(screen.getByRole("button", { name: "Ask" }));

    expect(screen.getByText("Enter a question.")).toBeInTheDocument();
    expect(askKnowledge).not.toHaveBeenCalled();
  });

  it("says it is working while the answer is written", async () => {
    vi.mocked(askKnowledge).mockReturnValue(new Promise(() => undefined));
    renderKnowledgeRoutes("/ask");

    await ask("VPN?");

    expect(screen.getByText(/can take up to a minute/)).toHaveAttribute("role", "status");
    expect(screen.getByRole("button", { name: "Asking…" })).toBeDisabled();
  });

  it("shows the error and keeps the question", async () => {
    vi.mocked(askKnowledge).mockRejectedValue(
      new ApiError(504, "AI_TIMEOUT", "The assistant took too long. Please try again."),
    );
    renderKnowledgeRoutes("/ask");

    await ask("VPN?");

    expect(await screen.findByRole("alert")).toHaveTextContent("The assistant took too long.");
    expect(screen.getByLabelText("Question")).toHaveValue("VPN?");
  });
});
