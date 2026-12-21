import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, ORGANIZATION_HEADER } from "../lib/api/client.ts";
import { DOC_ID, makeAnswer, makeDocument, makeSummary } from "../test/knowledgeFixtures.ts";
import { ORG_ID, pageOf } from "../test/ticketFixtures.ts";
import {
  askKnowledge,
  deleteDocument,
  getDocument,
  listDocuments,
  reindexDocument,
  updateDocument,
  uploadDocument,
} from "./knowledgeService.ts";

function stubFetch(body: unknown, status = 200) {
  const fetchMock = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(() =>
    Promise.resolve(
      new Response(body === undefined ? null : JSON.stringify(body), { status }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function lastCall(fetchMock: ReturnType<typeof stubFetch>) {
  const call = fetchMock.mock.calls.at(-1);
  if (!call) throw new Error("fetch was not called");
  const [url, init] = call;
  return { url, init, headers: init.headers as Record<string, string> };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("knowledge service", () => {
  it("lists documents of the organization with paging", async () => {
    const fetchMock = stubFetch(pageOf([makeSummary()]));

    const page = await listDocuments(ORG_ID, 2, 20);

    expect(page.items[0]?.title).toBe("VPN token reset");
    const { url, headers } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/knowledge/documents?page=2&pageSize=20");
    expect(headers[ORGANIZATION_HEADER]).toBe(ORG_ID);
  });

  it("loads one document with its text", async () => {
    const fetchMock = stubFetch(makeDocument());

    const document = await getDocument(ORG_ID, DOC_ID);

    expect(document.text).toContain("self-service portal");
    expect(lastCall(fetchMock).url).toBe(`/api/v1/knowledge/documents/${DOC_ID}`);
  });

  it("rejects a response without the text", async () => {
    stubFetch(makeSummary());

    await expect(getDocument(ORG_ID, DOC_ID)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  it("uploads the file as multipart form data", async () => {
    const fetchMock = stubFetch(makeDocument(), 201);
    const file = new File(["hello"], "vpn.txt", { type: "text/plain" });

    await uploadDocument(ORG_ID, { file, title: "  VPN  ", visibility: "EVERYONE" });

    const { url, init } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/knowledge/documents");
    expect(init.method).toBe("POST");
    const form = init.body as FormData;
    expect((form.get("file") as File).name).toBe("vpn.txt");
    expect(form.get("title")).toBe("VPN");
    expect(form.get("visibility")).toBe("EVERYONE");
  });

  it("leaves a blank title out so the server uses the file name", async () => {
    const fetchMock = stubFetch(makeDocument(), 201);
    const file = new File(["hello"], "vpn.txt");

    await uploadDocument(ORG_ID, { file, title: "   ", visibility: "STAFF" });

    expect((lastCall(fetchMock).init.body as FormData).has("title")).toBe(false);
  });

  it("sends only the changed fields", async () => {
    const fetchMock = stubFetch(makeDocument({ title: "New" }));

    await updateDocument(ORG_ID, DOC_ID, { title: "New" });

    const { init } = lastCall(fetchMock);
    expect(init.method).toBe("PATCH");
    expect(init.body).toBe('{"title":"New"}');
  });

  it("deletes a document (204)", async () => {
    const fetchMock = stubFetch(undefined, 204);

    await deleteDocument(ORG_ID, DOC_ID);

    expect(lastCall(fetchMock).init.method).toBe("DELETE");
  });

  it("queues a re-index and returns the summary", async () => {
    const fetchMock = stubFetch(makeSummary({ indexStatus: "PENDING" }), 202);

    const result = await reindexDocument(ORG_ID, DOC_ID);

    expect(result.indexStatus).toBe("PENDING");
    expect(lastCall(fetchMock).url).toBe(`/api/v1/knowledge/documents/${DOC_ID}/reindex`);
  });

  it("asks a question", async () => {
    const fetchMock = stubFetch(makeAnswer());

    const answer = await askKnowledge(ORG_ID, "How do I reset the VPN token?");

    expect(answer.citations[0]?.documentId).toBe(DOC_ID);
    const { url, init } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/knowledge/ask");
    expect(init.body).toBe('{"question":"How do I reset the VPN token?"}');
  });

  it("rejects an answer with a malformed citation", async () => {
    stubFetch(makeAnswer({ citations: [{ number: 1 } as never] }));

    await expect(askKnowledge(ORG_ID, "VPN?")).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });

  it("passes the backend's error through", async () => {
    stubFetch({ error: { code: "AI_TIMEOUT", message: "Too slow." }, requestId: "r1" }, 504);

    const error: unknown = await askKnowledge(ORG_ID, "VPN?").catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 504, code: "AI_TIMEOUT" });
  });
});
