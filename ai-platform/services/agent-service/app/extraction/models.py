"""Candidate-only extraction results; ordinary string formatting hides citizen data."""

from dataclasses import asdict, dataclass, field


class PrivateResult:
    def __repr__(self):
        return f"<{type(self).__name__}: private extraction data>"

    __str__ = __repr__


class ExtractionError(Exception):
    """Expose a fixed failure code instead of parser errors, paths or document text."""

    CODES = frozenset(
        {
            "invalid_document",
            "unsupported_type",
            "unsupported_language",
            "unsupported_layout",
            "unsupported_engine",
            "engine_unavailable",
            "size_limit",
            "page_limit",
            "pixel_limit",
            "encrypted_pdf",
            "processing_failed",
            "tool_unavailable",
            "processing_timeout",
            "output_limit",
        }
    )

    def __init__(self, code):
        self.code = code if code in self.CODES else "processing_failed"
        super().__init__("Document extraction failed: " + self.code)


@dataclass(frozen=True, repr=False)
class TextLine(PrivateResult):
    text: str
    page: int
    line: int
    confidence: float | None = None
    bbox: tuple[int, int, int, int] | None = None


@dataclass(frozen=True, repr=False)
class PageResult(PrivateResult):
    page: int
    method: str
    lines: tuple[TextLine, ...]
    flags: tuple[str, ...] = ()


@dataclass(frozen=True, repr=False)
class CandidateField(PrivateResult):
    value: str | None
    source_pages: tuple[int, ...]
    source_lines: tuple[int, ...]
    flags: tuple[str, ...] = ()

    # Neither OCR nor a parser can confirm identity data on the citizen's behalf.

    confirmed: bool = field(default=False, init=False)


@dataclass(frozen=True, repr=False)
class ExtractionResult(PrivateResult):
    pages: tuple[PageResult, ...]
    fields: dict[str, CandidateField]
    flags: tuple[str, ...]
    elapsed_seconds: float
    state: str = field(default="COMPLETED", init=False)
    review_required: bool = field(default=True, init=False)

    def candidate_payload(self):
        """Explicit private handoff only; never put this payload in logs or reports."""

        return asdict(self)
