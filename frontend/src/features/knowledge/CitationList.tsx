import { Link } from "react-router";

import type { Citation } from "../../types/knowledge.ts";

/**
 * The sources an AI text cites as [n]. Each excerpt is the document's own text,
 * word for word, so it is shown as a quotation, not as AI output.
 */
export function CitationList({ citations }: { citations: Citation[] }) {
  return (
    <ol className="citation-list">
      {citations.map((citation) => (
        <li key={citation.number} value={citation.number}>
          <p>
            <span className="muted">[{citation.number}]</span>{" "}
            <Link to={`/knowledge/${citation.documentId}`}>{citation.documentTitle}</Link>
          </p>
          <blockquote className="prewrap">{citation.excerpt}</blockquote>
        </li>
      ))}
    </ol>
  );
}
