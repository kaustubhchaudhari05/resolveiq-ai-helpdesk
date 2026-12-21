import { Route } from "react-router";

import { AskPage } from "../features/knowledge/AskPage.tsx";
import { KnowledgeDocumentPage } from "../features/knowledge/KnowledgeDocumentPage.tsx";
import { KnowledgeListPage } from "../features/knowledge/KnowledgeListPage.tsx";
import type { OrgRole } from "../types/me.ts";
import { renderInWorkspace } from "./renderWorkspace.tsx";

/** Renders the knowledge pages at `path` (see renderInWorkspace for the user). */
export function renderKnowledgeRoutes(path: string, role: OrgRole = "SUPPORT_AGENT") {
  return renderInWorkspace(
    path,
    role,
    <>
      <Route path="/knowledge" element={<KnowledgeListPage />} />
      <Route path="/knowledge/:documentId" element={<KnowledgeDocumentPage />} />
      <Route path="/ask" element={<AskPage />} />
    </>,
  );
}
