"""Validating an uploaded file and extracting its text.

Pure functions over the bytes given: no database, no network. Uploaded files are
untrusted input, so the type is decided from the extension *and* the content
(the client's content type is ignored), and every limit is checked here.
"""

import hashlib
import io
import logging
import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath

from pypdf import PdfReader

from app.core.errors import AppError

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 500
MAX_TEXT_CHARS = 1_000_000
FILENAME_MAX_LENGTH = 255
TITLE_MAX_LENGTH = 200

logger = logging.getLogger("app.knowledge")


class DocumentType(StrEnum):
    """Stored as the document's content type."""

    TEXT = "text/plain"
    MARKDOWN = "text/markdown"
    PDF = "application/pdf"


EXTENSIONS = {
    ".txt": DocumentType.TEXT,
    ".md": DocumentType.MARKDOWN,
    ".markdown": DocumentType.MARKDOWN,
    ".pdf": DocumentType.PDF,
}

# Kept: tab and newline. Removed: other C0/C1 controls, DEL and lone surrogates
# (PostgreSQL text cannot hold NUL; surrogates cannot be encoded).
_UNWANTED = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff]")
_BLANK_LINES = re.compile(r"\n{3,}")


@dataclass(frozen=True)
class ExtractedDocument:
    filename: str
    content_type: DocumentType
    size_bytes: int
    sha256: str
    text: str
    page_count: int | None

    @property
    def default_title(self) -> str:
        stem = PurePosixPath(self.filename).stem.strip()
        return (stem or self.filename)[:TITLE_MAX_LENGTH].strip()


def file_too_large() -> AppError:
    return AppError(
        413, "FILE_TOO_LARGE", f"The file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB."
    )


def _unsupported(message: str) -> AppError:
    return AppError(415, "UNSUPPORTED_FILE_TYPE", message)


def _unprocessable(code: str, message: str) -> AppError:
    return AppError(422, code, message)


def clean_filename(raw: str) -> str:
    """The file name without any path, control or formatting characters (such as
    right-to-left overrides), shortened to 255 characters keeping the extension."""
    name = raw.replace("\\", "/").rsplit("/", 1)[-1]
    name = unicodedata.normalize("NFC", name)
    name = "".join(ch for ch in name if not unicodedata.category(ch).startswith("C"))
    name = " ".join(name.split())
    if not name or name in {".", ".."}:
        raise _unprocessable("INVALID_FILENAME", "The file needs a name.")
    if len(name) > FILENAME_MAX_LENGTH:
        suffix = PurePosixPath(name).suffix[:16]
        name = name[: FILENAME_MAX_LENGTH - len(suffix)].rstrip() + suffix
    return name


def detect_type(filename: str, data: bytes) -> DocumentType:
    supported = ", ".join(sorted(EXTENSIONS))
    kind = EXTENSIONS.get(PurePosixPath(filename).suffix.lower())
    if kind is None:
        raise _unsupported(f"Supported file types: {supported}.")
    if kind is DocumentType.PDF and b"%PDF-" not in data[:1024]:
        raise _unsupported("The file is not a PDF.")
    return kind


def normalize_text(text: str) -> str:
    """Unicode NFC, \\n line endings, no control characters or trailing spaces,
    at most one blank line in a row; leading and trailing blank space removed."""
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _UNWANTED.sub("", text)
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return _BLANK_LINES.sub("\n\n", text).strip()


def _decode_text(data: bytes) -> str:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _unsupported("Text files must be UTF-8 encoded.") from None
    if "\x00" in text:
        raise _unsupported("The file is not a text file.")
    return text


def _too_long() -> AppError:
    return _unprocessable(
        "DOCUMENT_TOO_LONG",
        f"Documents may have at most {MAX_PDF_PAGES} pages and "
        f"{MAX_TEXT_CHARS:,} characters of text.",
    )


def _pdf_text(data: bytes) -> tuple[str, int]:
    """The text of every page (pages separated by a blank line) and the page count."""
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise _unprocessable(
                "TEXT_EXTRACTION_FAILED", "Password-protected PDFs are not supported."
            )
        page_count = len(reader.pages)
        if page_count > MAX_PDF_PAGES:
            raise _too_long()
        parts: list[str] = []
        raw_length = 0
        for page in reader.pages:
            page_text = page.extract_text() or ""
            raw_length += len(page_text)
            # Stop early; normalising can only shorten the text, but not by much.
            if raw_length > 2 * MAX_TEXT_CHARS:
                raise _too_long()
            parts.append(page_text)
    except AppError:
        raise
    except Exception as exc:  # a malformed PDF can fail anywhere in the parser
        logger.info("pdf text extraction failed", extra={"errorType": type(exc).__name__})
        raise _unprocessable(
            "TEXT_EXTRACTION_FAILED", "The text of this PDF could not be read."
        ) from None
    return "\n\n".join(parts), page_count


def extract_document(filename: str, data: bytes) -> ExtractedDocument:
    """Validate the file and extract its normalised text.

    Raises AppError: 413 FILE_TOO_LARGE, 415 UNSUPPORTED_FILE_TYPE, 422
    INVALID_FILENAME, TEXT_EXTRACTION_FAILED, DOCUMENT_EMPTY or DOCUMENT_TOO_LONG.
    CPU-bound for PDFs: call it off the event loop.
    """
    name = clean_filename(filename)
    if len(data) > MAX_FILE_BYTES:
        raise file_too_large()
    kind = detect_type(name, data)
    page_count: int | None = None
    if kind is DocumentType.PDF:
        raw, page_count = _pdf_text(data)
    else:
        raw = _decode_text(data)
    text = normalize_text(raw)
    if not text:
        message = (
            "No text was found in this PDF (scanned PDFs are not supported)."
            if kind is DocumentType.PDF
            else "The file is empty."
        )
        raise _unprocessable("DOCUMENT_EMPTY", message)
    if len(text) > MAX_TEXT_CHARS:
        raise _too_long()
    return ExtractedDocument(
        filename=name,
        content_type=kind,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        text=text,
        page_count=page_count,
    )
