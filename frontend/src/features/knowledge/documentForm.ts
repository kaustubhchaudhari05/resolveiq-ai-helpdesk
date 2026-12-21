/**
 * Checks before sending, mirroring the backend's limits so most mistakes are
 * shown at once. The backend still validates everything.
 */

export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const TITLE_MAX_LENGTH = 200;
export const QUESTION_MAX_LENGTH = 1000;
export const ACCEPTED_EXTENSIONS = [".txt", ".md", ".markdown", ".pdf"] as const;

export interface UploadErrors {
  file?: string;
  title?: string;
}

function extensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  // "notes" and ".md" (a dot file) have no extension, as on the server.
  return dot > 0 ? name.slice(dot).toLowerCase() : "";
}

export function validateUpload(file: File | null, title: string): UploadErrors {
  const errors: UploadErrors = {};
  if (file === null) {
    errors.file = "Choose a file.";
  } else if (!(ACCEPTED_EXTENSIONS as readonly string[]).includes(extensionOf(file.name))) {
    errors.file = "Only .txt, .md and .pdf files are supported.";
  } else if (file.size === 0) {
    errors.file = "The file is empty.";
  } else if (file.size > MAX_FILE_BYTES) {
    errors.file = "The file is larger than 10 MB.";
  }
  if (title.trim().length > TITLE_MAX_LENGTH) {
    errors.title = `Use at most ${String(TITLE_MAX_LENGTH)} characters.`;
  }
  return errors;
}

/** Title for an edit: required, unlike on upload. */
export function validateTitle(title: string): string | undefined {
  const trimmed = title.trim();
  if (trimmed === "") return "Enter a title.";
  if (trimmed.length > TITLE_MAX_LENGTH) {
    return `Use at most ${String(TITLE_MAX_LENGTH)} characters.`;
  }
  return undefined;
}

export function validateQuestion(question: string): string | undefined {
  const trimmed = question.trim();
  if (trimmed === "") return "Enter a question.";
  if (trimmed.length > QUESTION_MAX_LENGTH) {
    return `Use at most ${String(QUESTION_MAX_LENGTH)} characters.`;
  }
  return undefined;
}
