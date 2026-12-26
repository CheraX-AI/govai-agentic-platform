"""Embedding settings (Cloudflare Workers AI, OpenAI-compatible API), read from rag/.env."""

import os
from pathlib import Path
from urllib.parse import urlparse

from dotenv import dotenv_values
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
)

from app.embeddings.exceptions import EmbeddingConfigError, format_validation_error

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

# Limits the .env values are checked against
MAX_BATCH_SIZE = 50
MAX_RETRIES = 5
MAX_DIMENSIONS = 8192

# The endpoint is an OpenAI-compatible v1 API, e.g. Cloudflare's .../accounts/<id>/ai/v1
ENDPOINT_PATH_SUFFIX = "/v1"

# Every setting must be present in .env (or the environment); real environment variables win
REQUIRED_VARIABLES = [
    "EMBEDDING_ENDPOINT",
    "EMBEDDING_API_KEY",
    "EMBEDDING_MODEL",
    "EMBEDDING_DIMENSIONS",
    "EMBEDDING_BATCH_SIZE",
    "EMBEDDING_MAX_RETRIES",
    "EMBEDDING_RETRY_DELAY_SECONDS",
]


# Models

class EmbeddingSettings(BaseModel):
    """Embedding settings. The API key is a SecretStr so it is never printed or logged.

    Each field's alias is its .env name, so validation errors name the variable to fix.
    """

    model_config = ConfigDict(populate_by_name=True)

    endpoint: str = Field(alias="EMBEDDING_ENDPOINT")
    api_key: SecretStr = Field(alias="EMBEDDING_API_KEY")
    # The embedding model, e.g. @cf/qwen/qwen3-embedding-0.6b
    model: str = Field(alias="EMBEDDING_MODEL", min_length=1)
    # Vector size the model returns; every vector is checked against it
    dimensions: int = Field(alias="EMBEDDING_DIMENSIONS", ge=1, le=MAX_DIMENSIONS)
    batch_size: int = Field(alias="EMBEDDING_BATCH_SIZE", ge=1, le=MAX_BATCH_SIZE)
    max_retries: int = Field(alias="EMBEDDING_MAX_RETRIES", ge=0, le=MAX_RETRIES)
    retry_delay_seconds: float = Field(alias="EMBEDDING_RETRY_DELAY_SECONDS", ge=0, allow_inf_nan=False)

    @field_validator("endpoint")
    @classmethod
    def check_endpoint(cls, endpoint):

        # Document text and questions are only sent over HTTPS
        endpoint = endpoint.rstrip("/")
        url = urlparse(endpoint)
        if url.scheme != "https" or not url.netloc:
            raise ValueError("must be an https:// URL")

        # Only the OpenAI-compatible v1 API is supported
        if not url.path.endswith(ENDPOINT_PATH_SUFFIX):
            raise ValueError(f"must end with '{ENDPOINT_PATH_SUFFIX}'")

        return endpoint


# Public functions

def load_settings(environ=None, env_file=ENV_FILE):
    """Build EmbeddingSettings from the .env file.

    When environ is given (as in tests), only that mapping is used and no
    file is read.
    """

    # Read the .env file; real environment variables take priority over it
    if environ is None:
        environ = {**dotenv_values(env_file), **os.environ}

    # Every setting must be present and not blank
    values = {}
    for name in REQUIRED_VARIABLES:
        value = (environ.get(name) or "").strip()
        if not value:
            raise EmbeddingConfigError(f"{name} is required in .env")
        values[name] = value

    try:
        # Check the values and build the settings
        settings = EmbeddingSettings.model_validate(values)

    except ValidationError as error:
        # "from None" drops the Pydantic error, whose input values include the API key
        raise EmbeddingConfigError(format_validation_error(error)) from None

    return settings
