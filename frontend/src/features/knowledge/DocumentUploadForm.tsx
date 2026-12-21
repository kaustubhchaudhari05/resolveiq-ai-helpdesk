import { useState, type SubmitEvent } from "react";
import { Link, useNavigate } from "react-router";

import { ErrorNotice } from "../../components/ErrorNotice.tsx";
import { FormField } from "../../components/FormField.tsx";
import { useAction } from "../../hooks/useAction.ts";
import { ApiError } from "../../lib/api/client.ts";
import { fieldErrorsOf } from "../../lib/api/fieldErrors.ts";
import { isOneOf, isRecord } from "../../lib/api/validate.ts";
import { uploadDocument } from "../../services/knowledgeService.ts";
import { DOCUMENT_VISIBILITIES, type DocumentVisibility } from "../../types/knowledge.ts";
import {
  ACCEPTED_EXTENSIONS,
  TITLE_MAX_LENGTH,
  validateUpload,
  type UploadErrors,
} from "./documentForm.ts";
import { VISIBILITY_LABELS } from "./labels.ts";

/** The id of the document a 409 DOCUMENT_DUPLICATE points to, if any. */
export function duplicateOf(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.code !== "DOCUMENT_DUPLICATE") return null;
  const details = error.details;
  return isRecord(details) && typeof details.documentId === "string" ? details.documentId : null;
}

/** POST /knowledge/documents (staff). Opens the new document when done. */
export function DocumentUploadForm({ organizationId }: { organizationId: string }) {
  const navigate = useNavigate();
  const action = useAction();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [visibility, setVisibility] = useState<DocumentVisibility>("STAFF");
  const [errors, setErrors] = useState<UploadErrors>({});

  const handleSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const found = validateUpload(file, title);
    setErrors(found);
    action.reset();
    if (file === null || Object.keys(found).length > 0) return;
    action.run(
      () => uploadDocument(organizationId, { file, title, visibility }),
      (document) => {
        void navigate(`/knowledge/${document.id}`);
      },
    );
  };

  const serverTitleError = fieldErrorsOf(action.error).title;
  const duplicateId = duplicateOf(action.error);

  return (
    <form
      className="form form--compact"
      noValidate
      aria-label="Upload a document"
      onSubmit={handleSubmit}
    >
      {action.message && <ErrorNotice message={action.message} />}
      {duplicateId && (
        <p>
          <Link to={`/knowledge/${duplicateId}`}>Open the existing document</Link>
        </p>
      )}
      <FormField
        label="File"
        hint="Text, Markdown or PDF, at most 10 MB. Only the extracted text is kept."
        error={errors.file}
      >
        {(props) => (
          <input
            {...props}
            type="file"
            accept={ACCEPTED_EXTENSIONS.join(",")}
            required
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null);
            }}
          />
        )}
      </FormField>
      <FormField
        label="Title (optional)"
        hint="Leave empty to use the file name."
        error={errors.title ?? serverTitleError}
      >
        {(props) => (
          <input
            {...props}
            type="text"
            value={title}
            maxLength={TITLE_MAX_LENGTH}
            onChange={(event) => {
              setTitle(event.target.value);
            }}
          />
        )}
      </FormField>
      <FormField label="Visible to">
        {(props) => (
          <select
            {...props}
            value={visibility}
            onChange={(event) => {
              const value = event.target.value;
              if (isOneOf(DOCUMENT_VISIBILITIES, value)) setVisibility(value);
            }}
          >
            {DOCUMENT_VISIBILITIES.map((choice) => (
              <option key={choice} value={choice}>
                {VISIBILITY_LABELS[choice]}
              </option>
            ))}
          </select>
        )}
      </FormField>
      <div className="form__actions">
        <button type="submit" className="button button--primary" disabled={action.busy}>
          {action.busy ? "Uploading…" : "Upload"}
        </button>
      </div>
    </form>
  );
}
