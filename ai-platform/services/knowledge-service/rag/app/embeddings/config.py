"""Azure OpenAI embedding settings, read from the rag/.env file.

All model settings and the API key live in .env; nothing is hardcoded here
except the safety limits the values are checked against. Real environment
variables override the file, which is useful in CI.
"""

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

# The OpenAI-compatible v1 API of an Azure OpenAI or Azure AI Foundry resource
ENDPOINT_PATH = "/openai/v1"

# Every setting must be present in .env (or the environment)
REQUIRED_VARIABLES = [
    "AZURE_OPENAI_ENDPOINT",
    "AZURE_OPENAI_API_KEY",
    "EMBEDDING_MODEL",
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

    endpoint: str = Field(alias="AZURE_OPENAI_ENDPOINT")
    api_key: SecretStr = Field(alias="AZURE_OPENAI_API_KEY")
    # The Azure deployment name of the embedding model, e.g. text-embedding-3-small
    model: str = Field(alias="EMBEDDING_MODEL", min_length=1)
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

        # Other paths are older Azure APIs that need an api-version
        if url.path != ENDPOINT_PATH:
            raise ValueError(f"must end with '{ENDPOINT_PATH}'")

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
