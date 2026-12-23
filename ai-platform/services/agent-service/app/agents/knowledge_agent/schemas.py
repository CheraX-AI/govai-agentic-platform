"""Data models used by the Knowledge Agent."""

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Models


class KnowledgeSource(BaseModel):
    """One retrieved document chunk the agent may use as evidence for an answer."""

    chunk_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    document_title: str | None = None
    source_file: str | None = None
    page_number: int | None = None
    department_id: str | None = None
    service_id: str | None = None
    similarity: float | None = None
    distance: float | None = None
    document_id: str | None = None
    publication_status: str | None = None
    embedding_model: str | None = None
    document_date: str | None = None
    valid_until: str | None = None
    verification_status: str | None = None


class ServiceScope(BaseModel):
    """The government services the agent answers questions about.

    scope_id is a short label for logs and LangSmith metadata; description is
    the text placed in the prompt. department_id and service_id narrow the
    document search; None searches every published document.
    """

    scope_id: str = Field(min_length=1, pattern=r"^[a-z0-9_]+$")
    description: str = Field(min_length=1)
    department_id: str | None = None
    service_id: str | None = None


class AnswerSource(BaseModel):
    """Public citation fields already supported by the backend chat contract."""

    model_config = ConfigDict(extra="forbid", strict=True)

    number: int = Field(ge=1, le=100)
    title: str = Field(min_length=1, max_length=500)
    page: int = Field(ge=1, le=100000)

    @field_validator("title")
    @classmethod
    def check_title_bytes(cls, title):

        # The existing Go chat contract limits titles by UTF-8 bytes, not characters.

        if not title.strip() or len(title.encode("utf-8")) > 512:
            raise ValueError("Source title exceeds the chat contract limit")
        return title


class EvidenceReference(AnswerSource):
    """Private citation provenance; never serialize these fields to the client."""

    source_id: str = Field(min_length=1, max_length=256, pattern=r"^[A-Za-z0-9:._-]+$")
    document_id: str = Field(min_length=1, max_length=256, pattern=r"^[A-Za-z0-9:._-]+$")
    passage_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    document_date: str | None = Field(default=None, max_length=10)
    valid_until: str | None = Field(default=None, max_length=10)


class KnowledgeAnswer(BaseModel):
    """The answer, prompt identity and optional server-built source references."""

    answer: str
    scope: str
    prompt_version: str
    sources: list[AnswerSource] | None = None
    provenance: list[EvidenceReference] | None = None
