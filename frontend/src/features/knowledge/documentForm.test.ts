import { describe, expect, it } from "vitest";

import { makeDocument } from "../../test/knowledgeFixtures.ts";
import {
  MAX_FILE_BYTES,
  validateQuestion,
  validateTitle,
  validateUpload,
} from "./documentForm.ts";
import { indexingKey, parsePage } from "./KnowledgeListPage.tsx";
import { documentChanges, isDocumentId } from "./KnowledgeDocumentPage.tsx";
import { formatSize, indexFailureMessage } from "./labels.ts";

function fileOf(name: string, size: number): File {
  const file = new File(["x"], name);
  Object.defineProperty(file, "size", { value: size });
  return file;
}

describe("validateUpload", () => {
  it("accepts the supported types", () => {
    for (const name of ["a.txt", "a.md", "A.MARKDOWN", "a.pdf"]) {
      expect(validateUpload(fileOf(name, 10), "")).toEqual({});
    }
  });

  it.each([
    [null, "Choose a file."],
    [fileOf("a.docx", 10), "Only .txt, .md and .pdf files are supported."],
    [fileOf(".md", 10), "Only .txt, .md and .pdf files are supported."],
    [fileOf("notes", 10), "Only .txt, .md and .pdf files are supported."],
    [fileOf("a.txt", 0), "The file is empty."],
    [fileOf("a.txt", MAX_FILE_BYTES + 1), "The file is larger than 10 MB."],
  ])("rejects %s", (file, message) => {
    expect(validateUpload(file, "").file).toBe(message);
  });

  it("limits the optional title", () => {
    expect(validateUpload(fileOf("a.txt", 1), "x".repeat(201)).title).toMatch(/200/);
    expect(validateUpload(fileOf("a.txt", 1), ` ${"x".repeat(200)} `)).toEqual({});
  });
});

describe("validateTitle and validateQuestion", () => {
  it("requires text within the limits", () => {
    expect(validateTitle("  ")).toBe("Enter a title.");
    expect(validateTitle("x".repeat(201))).toMatch(/200/);
    expect(validateTitle(" VPN ")).toBeUndefined();
    expect(validateQuestion("")).toBe("Enter a question.");
    expect(validateQuestion("x".repeat(1001))).toMatch(/1000/);
    expect(validateQuestion("How?")).toBeUndefined();
  });
});

describe("helpers", () => {
  it("formats sizes", () => {
    expect(formatSize(512)).toBe("512 B");
    expect(formatSize(1536)).toBe("1.5 KB");
    expect(formatSize(10 * 1024 * 1024)).toBe("10.0 MB");
  });

  it("explains index failures without showing unknown codes", () => {
    expect(indexFailureMessage("LLM_UNAVAILABLE")).toBe("The embedding model was not reachable.");
    expect(indexFailureMessage("SOMETHING_NEW")).toBe("Indexing failed.");
    expect(indexFailureMessage(null)).toBe("Indexing failed.");
  });

  it("parses the page parameter", () => {
    expect(parsePage(null)).toBe(1);
    expect(parsePage("3")).toBe(3);
    for (const bad of ["0", "-1", "1.5", "abc", "99999"]) expect(parsePage(bad)).toBe(1);
  });

  it("keys polling on the documents being indexed", () => {
    const ready = makeDocument();
    const pending = makeDocument({ id: "p", indexStatus: "PENDING" });
    const running = makeDocument({ id: "r", indexStatus: "RUNNING" });
    expect(indexingKey([ready])).toBeNull();
    expect(indexingKey([ready, pending, running])).toBe("p,r");
  });

  it("checks document ids", () => {
    expect(isDocumentId("dddddddd-0000-0000-0000-000000000001")).toBe(true);
    expect(isDocumentId("42")).toBe(false);
    expect(isDocumentId(undefined)).toBe(false);
  });

  it("finds only real changes", () => {
    const document = makeDocument();
    expect(documentChanges(document, " VPN token reset ", "STAFF")).toEqual({});
    expect(documentChanges(document, "VPN", "EVERYONE")).toEqual({
      title: "VPN",
      visibility: "EVERYONE",
    });
  });
});
