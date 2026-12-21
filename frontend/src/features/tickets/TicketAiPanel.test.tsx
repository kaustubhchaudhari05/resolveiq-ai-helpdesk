import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../lib/api/client.ts";
import {
  applySuggestions,
  getTicketAnalysis,
  requestTicketAnalysis,
} from "../../services/aiService.ts";
import { listAllMembers } from "../../services/memberService.ts";
import { getTicket, listComments } from "../../services/ticketService.ts";
import { renderTicketRoutes } from "../../test/renderTicketRoutes.tsx";
import {
  ANALYSIS_ID,
  makeAnalysis,
  makeTicket,
  MEMBERS,
  ORG_ID,
  pageOf,
} from "../../test/ticketFixtures.ts";
import { applicableFields, failureMessage } from "./TicketAiPanel.tsx";
import { FAST_POLL_MS, pollDelay, SLOW_POLL_MS } from "../../hooks/usePollWhile.ts";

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

beforeEach(() => {
  vi.mocked(getTicket).mockResolvedValue(makeTicket());
  vi.mocked(listComments).mockResolvedValue(pageOf([]));
  vi.mocked(listAllMembers).mockResolvedValue(MEMBERS);
  vi.mocked(getTicketAnalysis).mockResolvedValue(makeAnalysis());
});

afterEach(() => {
  vi.useRealTimers();
});

function panel() {
  return within(screen.getByRole("region", { name: "AI suggestions" }));
}

async function findPanel() {
  await screen.findByRole("region", { name: "AI suggestions" });
  return panel();
}

function row(name: string) {
  return within(panel().getByRole("row", { name: new RegExp(`^${name}`) }));
}

describe("TicketAiPanel", () => {
  it("is not shown to employees, and nothing is loaded for them", async () => {
    renderTicketRoutes("/tickets/42", "EMPLOYEE");

    await screen.findByRole("heading", { level: 2, name: /VPN drops every hour/ });
    expect(screen.queryByRole("region", { name: "AI suggestions" })).not.toBeInTheDocument();
    expect(getTicketAnalysis).not.toHaveBeenCalled();
  });

  it("marks the suggestions as AI-generated and compares them with the ticket", async () => {
    renderTicketRoutes("/tickets/42");
    const ai = await findPanel();

    await ai.findByText("The VPN disconnects every hour with error 809.");
    expect(ai.getByText("AI-generated · check before applying")).toBeInTheDocument();
    expect(ai.getByText(/qwen3\.5:4b-q4_K_M/)).toBeInTheDocument();
    expect(getTicketAnalysis).toHaveBeenCalledWith(ORG_ID, 42, expect.any(AbortSignal));

    expect(row("Category").getByText("Matches")).toBeInTheDocument();
    expect(row("Category").queryByRole("checkbox")).not.toBeInTheDocument();
    expect(row("Affected service").getByText("VPN gateway")).toBeInTheDocument();
    expect(row("Affected service").getByRole("checkbox")).toBeChecked();
    expect(row("Priority").getByText("High")).toBeInTheDocument();
    expect(row("Priority").getByText("Several people lose the VPN every hour.")).toBeVisible();
    expect(row("Priority").getByRole("checkbox")).toBeChecked();
  });

  it("applies only the ticked suggestions and shows the updated ticket", async () => {
    const user = userEvent.setup();
    vi.mocked(applySuggestions).mockResolvedValue(
      makeTicket({ priority: "HIGH", updatedAt: "2026-12-18T09:10:00Z" }),
    );
    renderTicketRoutes("/tickets/42");
    await findPanel();
    await panel().findByRole("checkbox", { name: "Apply suggested affected service" });

    await user.click(panel().getByRole("checkbox", { name: "Apply suggested affected service" }));
    await user.click(panel().getByRole("button", { name: "Apply selected" }));

    expect(applySuggestions).toHaveBeenCalledWith(ORG_ID, 42, ANALYSIS_ID, ["priority"]);
    await waitFor(() => {
      expect(row("Priority").getByText("Matches")).toBeInTheDocument();
    });
    expect(row("Affected service").getByRole("checkbox")).toBeChecked();
  });

  it("cannot apply when nothing is ticked", async () => {
    const user = userEvent.setup();
    renderTicketRoutes("/tickets/42");
    await findPanel();
    for (const name of ["affected service", "priority"]) {
      await user.click(
        await panel().findByRole("checkbox", { name: `Apply suggested ${name}` }),
      );
    }

    expect(panel().getByRole("button", { name: "Apply selected" })).toBeDisabled();
  });

  it("reloads the analysis when a newer one exists", async () => {
    const user = userEvent.setup();
    vi.mocked(applySuggestions).mockRejectedValue(
      new ApiError(409, "AI_ANALYSIS_OUTDATED", "A newer AI analysis of this ticket exists."),
    );
    renderTicketRoutes("/tickets/42");
    await findPanel();
    await user.click(await panel().findByRole("button", { name: "Apply selected" }));

    expect(await panel().findByRole("alert")).toHaveTextContent(
      "A newer AI analysis of this ticket exists.",
    );
    expect(getTicketAnalysis).toHaveBeenCalledTimes(2);
  });

  it("warns when the ticket text changed after the analysis", async () => {
    vi.mocked(getTicketAnalysis).mockResolvedValue(makeAnalysis({ ticketChanged: true }));
    renderTicketRoutes("/tickets/42");

    expect(
      await (await findPanel()).findByText(/The ticket text changed after this analysis/),
    ).toBeInTheDocument();
  });

  it("offers an analysis when there is none", async () => {
    const user = userEvent.setup();
    vi.mocked(getTicketAnalysis).mockResolvedValue(null);
    vi.mocked(requestTicketAnalysis).mockResolvedValue(
      makeAnalysis({ status: "PENDING", summary: null }),
    );
    renderTicketRoutes("/tickets/42");
    const ai = await findPanel();
    await ai.findByText("No AI analysis yet.");

    await user.click(ai.getByRole("button", { name: "Analyse" }));

    expect(requestTicketAnalysis).toHaveBeenCalledWith(ORG_ID, 42);
    expect(await ai.findByRole("status")).toHaveTextContent("Analysing…");
  });

  it("polls a running analysis until it finishes, then stops", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(getTicketAnalysis)
      .mockResolvedValueOnce(makeAnalysis({ status: "PENDING", summary: null }))
      .mockResolvedValueOnce(makeAnalysis({ status: "RUNNING", summary: null }))
      .mockResolvedValue(makeAnalysis());
    renderTicketRoutes("/tickets/42");
    const ai = await findPanel();
    expect(await ai.findByRole("status")).toHaveTextContent("Analysing…");

    await act(() => vi.advanceTimersByTimeAsync(FAST_POLL_MS));
    await act(() => vi.advanceTimersByTimeAsync(FAST_POLL_MS));

    await ai.findByText("The VPN disconnects every hour with error 809.");
    expect(getTicketAnalysis).toHaveBeenCalledTimes(3);
    await act(() => vi.advanceTimersByTimeAsync(SLOW_POLL_MS * 3));
    expect(getTicketAnalysis).toHaveBeenCalledTimes(3);
  });

  it("explains a failed analysis and offers another try", async () => {
    const user = userEvent.setup();
    vi.mocked(getTicketAnalysis).mockResolvedValue(
      makeAnalysis({ status: "FAILED", errorCode: "LLM_UNAVAILABLE", summary: null }),
    );
    vi.mocked(requestTicketAnalysis).mockResolvedValue(
      makeAnalysis({ status: "PENDING", summary: null }),
    );
    renderTicketRoutes("/tickets/42");
    const ai = await findPanel();

    await ai.findByText("The AI model is not reachable right now.");
    await user.click(ai.getByRole("button", { name: "Try again" }));

    expect(requestTicketAnalysis).toHaveBeenCalled();
  });

  it("shows an analysis already in progress instead of starting another", async () => {
    const user = userEvent.setup();
    vi.mocked(getTicketAnalysis)
      .mockResolvedValueOnce(makeAnalysis({ status: "FAILED", errorCode: "LLM_TIMEOUT" }))
      .mockResolvedValue(makeAnalysis({ status: "RUNNING", summary: null }));
    vi.mocked(requestTicketAnalysis).mockRejectedValue(
      new ApiError(409, "AI_ANALYSIS_IN_PROGRESS", "Already in progress."),
    );
    renderTicketRoutes("/tickets/42");
    const ai = await findPanel();

    await user.click(await ai.findByRole("button", { name: "Try again" }));

    expect(await ai.findByText("Analysing… This can take a minute.")).toBeInTheDocument();
    expect(ai.getByRole("alert")).toHaveTextContent("Already in progress.");
  });

  it("is read-only on a closed ticket", async () => {
    vi.mocked(getTicket).mockResolvedValue(
      makeTicket({ status: "CLOSED", closedAt: "2026-12-18T10:00:00Z", availableTransitions: [] }),
    );
    renderTicketRoutes("/tickets/42");
    const ai = await findPanel();

    await ai.findByText("The VPN disconnects every hour with error 809.");
    expect(ai.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(ai.queryByRole("button")).not.toBeInTheDocument();
  });

  it("shows a load error with Retry", async () => {
    const user = userEvent.setup();
    vi.mocked(getTicketAnalysis)
      .mockRejectedValueOnce(new ApiError(0, "NETWORK_ERROR", "The server cannot be reached."))
      .mockResolvedValue(makeAnalysis());
    renderTicketRoutes("/tickets/42");
    const ai = await findPanel();

    await user.click(await ai.findByRole("button", { name: "Retry" }));

    await ai.findByText("The VPN disconnects every hour with error 809.");
  });
});

describe("AI panel helpers", () => {
  it("polls fast for a minute, then slower", () => {
    expect(pollDelay(0)).toBe(FAST_POLL_MS);
    expect(pollDelay(59_999)).toBe(FAST_POLL_MS);
    expect(pollDelay(60_000)).toBe(SLOW_POLL_MS);
  });

  it("names failures in plain words, with a fallback", () => {
    expect(failureMessage("LLM_TIMEOUT")).toBe("The AI model took too long to answer.");
    expect(failureMessage("SOMETHING_NEW")).toBe("The analysis failed.");
    expect(failureMessage(null)).toBe("The analysis failed.");
  });

  it("offers only suggestions that exist and differ", () => {
    const ticket = makeTicket();
    expect(applicableFields(ticket, makeAnalysis())).toEqual(["affectedService", "priority"]);
    expect(applicableFields(ticket, makeAnalysis({ affectedService: null }))).toEqual([
      "priority",
    ]);
  });
});
