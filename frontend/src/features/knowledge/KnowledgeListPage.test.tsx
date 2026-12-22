import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FAST_POLL_MS, SLOW_POLL_MS } from "../../hooks/usePollWhile.ts";
import { ApiError } from "../../lib/api/client.ts";
import { getDocument, listDocuments, uploadDocument } from "../../services/knowledgeService.ts";
import { DOC_ID, makeDocument, makeSummary, OTHER_DOC_ID } from "../../test/knowledgeFixtures.ts";
import { fakeRealtime } from "../../test/fakeRealtime.ts";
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

const summary = makeSummary;

beforeEach(() => {
  vi.mocked(listDocuments).mockResolvedValue(pageOf([summary()]));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("KnowledgeListPage", () => {
  it("lists documents with their visibility and index status", async () => {
    renderKnowledgeRoutes("/knowledge");

    const link = await screen.findByRole("link", { name: "VPN token reset" });
    expect(link).toHaveAttribute("href", `/knowledge/${DOC_ID}`);
    const row = within(link.closest("tr") as HTMLElement);
    expect(row.getByText("Staff only")).toBeInTheDocument();
    expect(row.getByText("Searchable")).toBeInTheDocument();
    expect(row.getByText("1.5 KB")).toBeInTheDocument();
    expect(row.getByText("alice.admin")).toBeInTheDocument();
    expect(listDocuments).toHaveBeenCalledWith(ORG_ID, 1, 20, expect.any(AbortSignal));
  });

  it("offers uploading to staff only", async () => {
    renderKnowledgeRoutes("/knowledge");
    expect(await screen.findByText("Upload a document")).toBeInTheDocument();
  });

  it("shows employees the shared documents without upload", async () => {
    vi.mocked(listDocuments).mockResolvedValue(pageOf([summary({ visibility: "EVERYONE" })]));
    renderKnowledgeRoutes("/knowledge", "EMPLOYEE");

    await screen.findByRole("link", { name: "VPN token reset" });
    expect(screen.queryByText("Upload a document")).not.toBeInTheDocument();
    expect(screen.getByText(/shares with everyone/)).toBeInTheDocument();
  });

  it("shows an empty state", async () => {
    vi.mocked(listDocuments).mockResolvedValue(pageOf([]));
    renderKnowledgeRoutes("/knowledge");

    expect(await screen.findByText(/No documents yet/)).toBeInTheDocument();
  });

  it("shows an error with retry", async () => {
    vi.mocked(listDocuments)
      .mockRejectedValueOnce(new ApiError(503, "SERVICE_UNAVAILABLE", "Try later."))
      .mockResolvedValue(pageOf([summary()]));
    renderKnowledgeRoutes("/knowledge");

    await userEvent.click(await screen.findByRole("button", { name: "Retry" }));

    expect(await screen.findByRole("link", { name: "VPN token reset" })).toBeInTheDocument();
  });

  it("pages through the list in the URL", async () => {
    vi.mocked(listDocuments).mockResolvedValue(pageOf([summary()], { total: 45 }));
    renderKnowledgeRoutes("/knowledge?page=2");

    await screen.findByText(/Page 2 of 3/);
    await userEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(await screen.findByText(/Page 3 of 3/)).toBeInTheDocument();
    expect(screen.getByTestId("location")).toHaveTextContent("/knowledge?page=3");
  });

  it("refreshes while a document is being indexed", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(listDocuments)
      .mockResolvedValueOnce(pageOf([summary({ indexStatus: "PENDING" })]))
      .mockResolvedValueOnce(pageOf([summary({ indexStatus: "RUNNING" })]))
      .mockResolvedValue(pageOf([summary()]));
    renderKnowledgeRoutes("/knowledge");

    expect(await screen.findByText("Waiting to index")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(FAST_POLL_MS));
    await act(() => vi.advanceTimersByTimeAsync(FAST_POLL_MS));

    expect(await screen.findByText("Searchable")).toBeInTheDocument();
    expect(listDocuments).toHaveBeenCalledTimes(3);
    await act(() => vi.advanceTimersByTimeAsync(SLOW_POLL_MS * 3));
    expect(listDocuments).toHaveBeenCalledTimes(3);
  });

  it("reloads on realtime events instead of polling while connected", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(listDocuments)
      .mockResolvedValueOnce(pageOf([summary({ indexStatus: "PENDING" })]))
      .mockResolvedValue(pageOf([summary()]));
    const realtime = fakeRealtime("live");
    renderKnowledgeRoutes("/knowledge", "SUPPORT_AGENT", realtime.value);

    expect(await screen.findByText("Waiting to index")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(FAST_POLL_MS * 3));
    expect(listDocuments).toHaveBeenCalledTimes(1);

    act(() => {
      realtime.emit({
        type: "knowledge_document.changed",
        documentId: DOC_ID,
        indexStatus: "READY",
      });
    });

    expect(await screen.findByText("Searchable")).toBeInTheDocument();
    expect(listDocuments).toHaveBeenCalledTimes(2);
  });
});

describe("DocumentUploadForm", () => {
  async function openForm() {
    renderKnowledgeRoutes("/knowledge");
    await userEvent.click(await screen.findByText("Upload a document"));
    return within(screen.getByRole("form", { name: "Upload a document" }));
  }

  it("uploads and opens the new document", async () => {
    const uploaded = makeDocument({ id: OTHER_DOC_ID, indexStatus: "PENDING" });
    vi.mocked(uploadDocument).mockResolvedValue(uploaded);
    vi.mocked(getDocument).mockResolvedValue(uploaded);
    const form = await openForm();
    const file = new File(["hello"], "vpn.txt", { type: "text/plain" });

    await userEvent.upload(form.getByLabelText("File"), file);
    await userEvent.type(form.getByLabelText("Title (optional)"), "VPN");
    await userEvent.selectOptions(form.getByLabelText("Visible to"), "EVERYONE");
    await userEvent.click(form.getByRole("button", { name: "Upload" }));

    expect(await screen.findByTestId("location")).toHaveTextContent(`/knowledge/${OTHER_DOC_ID}`);
    expect(uploadDocument).toHaveBeenCalledWith(ORG_ID, {
      file,
      title: "VPN",
      visibility: "EVERYONE",
    });
  });

  it("checks the file before sending", async () => {
    const user = userEvent.setup({ applyAccept: false });
    const form = await openForm();

    await user.click(form.getByRole("button", { name: "Upload" }));
    expect(form.getByText("Choose a file.")).toBeInTheDocument();

    await user.upload(form.getByLabelText("File"), new File(["x"], "report.docx"));
    await user.click(form.getByRole("button", { name: "Upload" }));
    expect(form.getByText("Only .txt, .md and .pdf files are supported.")).toBeInTheDocument();
    expect(uploadDocument).not.toHaveBeenCalled();
  });

  it("links to the existing document for a duplicate", async () => {
    vi.mocked(uploadDocument).mockRejectedValue(
      new ApiError(409, "DOCUMENT_DUPLICATE", "This file was already uploaded.", "r1", {
        documentId: OTHER_DOC_ID,
      }),
    );
    const form = await openForm();

    await userEvent.upload(form.getByLabelText("File"), new File(["x"], "vpn.txt"));
    await userEvent.click(form.getByRole("button", { name: "Upload" }));

    expect(await form.findByText("This file was already uploaded.")).toBeInTheDocument();
    expect(form.getByRole("link", { name: "Open the existing document" })).toHaveAttribute(
      "href",
      `/knowledge/${OTHER_DOC_ID}`,
    );
  });
});
