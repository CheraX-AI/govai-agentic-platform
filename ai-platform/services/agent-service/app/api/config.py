"""Agent API settings, read from .env."""

import os
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    model_validator,
)

from app.deadline import DEFAULT_BUDGET_SECONDS, MAX_BUDGET_SECONDS
from app.llm.exceptions import format_validation_error

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

AUTH_MODE_BEARER = "bearer"
AUTH_MODE_NONE = "none"

# Long enough to be unguessable; core-service accepts at most 8192 characters
MIN_TOKEN_LENGTH = 32
MAX_TOKEN_LENGTH = 8192

# The agent's own time budget per chat request; core-service's header can only shorten it
MIN_DEADLINE_SECONDS = 5

# LangSmith settings: tracing sends prompts and answers to LangSmith's cloud unless both are hidden
TRACING_VARIABLES = ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2")
HIDE_VARIABLES = ("LANGSMITH_HIDE_INPUTS", "LANGSMITH_HIDE_OUTPUTS")
ALLOW_CONTENT_VARIABLE = "LANGSMITH_ALLOW_CONTENT"
TRUE_VALUES = {"true", "1", "yes"}


# Errors

class AgentAPIConfigError(ValueError):
    """The agent API settings are missing or invalid."""


# Models

class AgentAPISettings(BaseModel):
    """How callers authenticate. The token is a SecretStr so it is never printed or logged.

    bearer: every chat request needs "Authorization: Bearer <AGENT_API_TOKEN>".
    none: no token; only for local development with the port bound to 127.0.0.1.
    """

    model_config = ConfigDict(populate_by_name=True)

    auth_mode: Literal["bearer", "none"] = Field(alias="AGENT_API_AUTH_MODE")
    token: SecretStr | None = Field(default=None, alias="AGENT_API_TOKEN")
    request_deadline_seconds: float = Field(
        default=DEFAULT_BUDGET_SECONDS,
        alias="AGENT_REQUEST_DEADLINE_SECONDS",
        ge=MIN_DEADLINE_SECONDS,
        le=MAX_BUDGET_SECONDS,
        allow_inf_nan=False,
    )

    # Structured answer blocks next to the answer; off until core-service and auth-service accept them
    structured_blocks: bool = Field(default=False, alias="AGENT_STRUCTURED_BLOCKS")

    @model_validator(mode="after")
    def check_token(self):

        token = self.token.get_secret_value() if self.token is not None else ""

        if self.auth_mode == AUTH_MODE_NONE:
            # A token that is never checked would give a false sense of protection
            if token:
                raise ValueError("AGENT_API_TOKEN must be empty when AGENT_API_AUTH_MODE is none")
            return self

        if not MIN_TOKEN_LENGTH <= len(token) <= MAX_TOKEN_LENGTH:
            raise ValueError(f"AGENT_API_TOKEN must be {MIN_TOKEN_LENGTH}-{MAX_TOKEN_LENGTH} characters")

        # The same characters core-service allows in a bearer token
        for character in token:
            if not 33 <= ord(character) <= 126:
                raise ValueError("AGENT_API_TOKEN must be printable ASCII without spaces")

        return self


# Public functions

def load_api_settings(environ=None, env_file=ENV_FILE):
    """Build AgentAPISettings from the .env file.

    When environ is given (as in tests), only that mapping is used and no
    file is read.
    """

    # LangSmith reads only the real environment, so that is what is checked; tests pass their own mapping
    check_tracing_privacy(os.environ if environ is None else environ)

    # Read the .env file; real environment variables take priority over it
    if environ is None:
        environ = {**dotenv_values(env_file), **os.environ}

    # The mode must be chosen on purpose; there is no default
    auth_mode = (environ.get("AGENT_API_AUTH_MODE") or "").strip()
    if not auth_mode:
        raise AgentAPIConfigError("AGENT_API_AUTH_MODE is required in .env (bearer or none)")

    values = {"AGENT_API_AUTH_MODE": auth_mode}
    token = (environ.get("AGENT_API_TOKEN") or "").strip()
    if token:
        values["AGENT_API_TOKEN"] = token

    deadline = (environ.get("AGENT_REQUEST_DEADLINE_SECONDS") or "").strip()
    if deadline:
        values["AGENT_REQUEST_DEADLINE_SECONDS"] = deadline

    structured_blocks = (environ.get("AGENT_STRUCTURED_BLOCKS") or "").strip()
    if structured_blocks:
        values["AGENT_STRUCTURED_BLOCKS"] = structured_blocks

    try:
        settings = AgentAPISettings.model_validate(values)

    except ValidationError as error:
        # "from None" drops the Pydantic error, whose input values include the token
        raise AgentAPIConfigError(format_validation_error(error)) from None

    return settings


def check_tracing_privacy(environ):
    """Refuse to start when LangSmith tracing would send citizen questions and answers off the server.

    Tracing is allowed with both LANGSMITH_HIDE_INPUTS and LANGSMITH_HIDE_OUTPUTS true,
    or with LANGSMITH_ALLOW_CONTENT=true for synthetic test questions only.
    """

    # Tracing off: nothing leaves the server
    tracing = False
    for name in TRACING_VARIABLES:
        if is_true(environ.get(name)):
            tracing = True

    if not tracing:
        return

    # Both hidden, or content allowed on purpose
    hidden = True
    for name in HIDE_VARIABLES:
        if not is_true(environ.get(name)):
            hidden = False

    if hidden or is_true(environ.get(ALLOW_CONTENT_VARIABLE)):
        return

    raise AgentAPIConfigError(
        "LANGSMITH_TRACING is on without LANGSMITH_HIDE_INPUTS and LANGSMITH_HIDE_OUTPUTS set to true; "
        f"set both, or {ALLOW_CONTENT_VARIABLE}=true for synthetic test questions only"
    )


# Helper functions

def is_true(value):

    true = (value or "").strip().lower() in TRUE_VALUES

    return true
