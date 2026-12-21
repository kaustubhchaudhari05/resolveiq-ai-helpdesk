import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FAST_POLL_MS } from "../../hooks/usePollWhile.ts";
import { ApiError } from "../../lib/api/client.ts";
import {
  deleteDocument,
  getDocument,
  listDocuments,
  reindexDocument,
  updateDocument,
} from "../../services/knowledgeService.ts";
import { DOC_ID, makeDocument, makeSummary } from "../../test/knowledgeFixtures.ts";
import { renderKnowledgeRoutes } from "../../test/renderKnowledgeRoutes.tsx";
import { ORG_ID, pageOf } from "../../test/ticketFixtures.ts";

vi.mock("../../services/knowledgeService.ts", () => ({
  listDocuments: vi.fn(),
  getDocument: vi.fn(),
  uploadDocument: vi.fn(),
  updateDocument: vi.fn(),
  deleteDocument: vi.fn(),
  reindexDocument: vi.fn(),
  askKnowledge: vi.fn(),
}));

const PATH = `/knowledge/${DOC_ID}`;

beforeEach(() => {
  vi.mocked(getDocument).mockResolvedValue(makeDocument());
});

afterEach(() => {
  vi.useRealTimers();
});

describe("KnowledgeDocumentPage", () => {
  it("shows the document's details and extracted text", async () => {
    renderKnowledgeRoutes(PATH);

    expect(await screen.findByRole("heading", { name: "VPN token reset" })).toBeInTheDocument();
    expect(screen.getByText("Searchable")).toBeInTheDocument();
    expect(screen.getByText(/vpn\.txt \(Text, 1\.5 KB\)/)).toBeInTheDocument();
    expect(screen.getByText(/Open the self-service portal/)).toBeInTheDocument();
    expect(getDocument).toHaveBeenCalledWith(ORG_ID, DOC_ID, expect.any(AbortSignal));
  });

  it("treats an invalid id as not found without asking the server", () => {
    renderKnowledgeRoutes("/knowledge/42");

    expect(screen.getByRole("heading", { name: "Document not found" })).toBeInTheDocument();
    expect(getDocument).not.toHaveBeenCalled();
  });

  it("shows not found for a hidden or missing document", async () => {
    vi.mocked(getDocument).mockRejectedValue(
      new ApiError(404, "KNOWLEDGE_DOCUMENT_NOT_FOUND", "Not found."),
    );
    renderKnowledgeRoutes(PATH, "EMPLOYEE");

    expect(await screen.findByRole("heading", { name: "Document not found" })).toBeInTheDocument();
  });

  it("gives employees no management actions", async () => {
    vi.mocked(getDocument).mockResolvedValue(makeDocument({ visibility: "EVERYONE" }));
    renderKnowledgeRoutes(PATH, "EMPLOYEE");

    await screen.findByRole("heading", { name: "VPN token reset" });
    for (const name of ["Edit", "Re-index", "Delete"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  it("explains a failed index", async () => {
    vi.mocked(getDocument).mockResolvedValue(
      makeDocument({ indexStatus: "FAILED", indexErrorCode: "LLM_UNAVAILABLE", chunkCount: 0 }),
    );
    renderKnowledgeRoutes(PATH);

    expect(
      await screen.findByText(/Not searchable: The embedding model was not reachable\./),
    ).toBeInTheDocument();
  });

  it("saves only the changed fields", async () => {
    vi.mocked(updateDocument).mockResolvedValue(
      makeDocument({ title: "VPN guide", visibility: "EVERYONE" }),
    );
    renderKnowledgeRoutes(PATH);
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const form = within(screen.getByRole("form", { name: "Edit document" }));

    await userEvent.clear(form.getByLabelText("Title"));
    await userEvent.type(form.getByLabelText("Title"), "VPN guide");
    await userEvent.click(form.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("heading", { name: "VPN guide" })).toBeInTheDocument();
    expect(updateDocument).toHaveBeenCalledWith(ORG_ID, DOC_ID, { title: "VPN guide" });
  });

  it("does not send an edit without changes", async () => {
    renderKnowledgeRoutes(PATH);
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));

    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(updateDocument).not.toHaveBeenCalled();
    expect(screen.queryByRole("form", { name: "Edit document" })).not.toBeInTheDocument();
  });

  it("requires a title when editing", async () => {
    renderKnowledgeRoutes(PATH);
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));

    await userEvent.clear(screen.getByLabelText("Title"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(screen.getByText("Enter a title.")).toBeInTheDocument();
    expect(updateDocument).not.toHaveBeenCalled();
  });

  it("re-indexes and follows the status until it is ready", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(reindexDocument).mockResolvedValue(makeSummary({ indexStatus: "PENDING" }));
    vi.mocked(getDocument)
      .mockResolvedValueOnce(makeDocument())
      .mockResolvedValueOnce(makeDocument({ indexStatus: "RUNNING" }))
      .mockResolvedValue(makeDocument({ chunkCount: 2 }));
    renderKnowledgeRoutes(PATH);

    await userEvent.click(await screen.findByRole("button", { name: "Re-index" }));
    expect(await screen.findByText("Waiting to index")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Re-index" })).toBeDisabled();

    await act(() => vi.advanceTimersByTimeAsync(FAST_POLL_MS));
    expect(await screen.findByText("Indexing")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(FAST_POLL_MS));
    expect(await screen.findByText(/2 parts/)).toBeInTheDocument();
  });

  it("shows why a re-index was refused", async () => {
    vi.mocked(reindexDocument).mockRejectedValue(
      new ApiError(409, "INDEX_IN_PROGRESS", "The document is already being indexed."),
    );
    renderKnowledgeRoutes(PATH);

    await userEvent.click(await screen.findByRole("button", { name: "Re-index" }));

    expect(await screen.findByText("The document is already being indexed.")).toBeInTheDocument();
  });

  it("deletes after confirmation and returns to the list", async () => {
    vi.mocked(deleteDocument).mockResolvedValue();
    vi.mocked(listDocuments).mockResolvedValue(pageOf([]));
    renderKnowledgeRoutes(PATH);

    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    const dialog = within(screen.getByRole("alertdialog", { name: "Confirm deleting" }));
    expect(deleteDocument).not.toHaveBeenCalled();
    await userEvent.click(dialog.getByRole("button", { name: "Yes, delete" }));

    await waitFor(() => {
      expect(screen.getByTestId("location")).toHaveTextContent(/^\/knowledge$/);
    });
    expect(deleteDocument).toHaveBeenCalledWith(ORG_ID, DOC_ID);
  });

  it("can cancel deleting", async () => {
    renderKnowledgeRoutes(PATH);

    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(deleteDocument).not.toHaveBeenCalled();
  });
});
