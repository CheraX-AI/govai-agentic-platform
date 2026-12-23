"""The tools the Application Agent needs, with no identity arguments; an adapter implements them per citizen run."""

from typing import Protocol

# Errors

class ToolError(Exception):
    """A tool call failed; the message never holds personal values."""


class ToolUnavailableError(ToolError):
    """The tool timed out, is down, or no time was left to call it."""


class ToolRejectedError(ToolError):
    """The backend refused the call or returned data that does not match the contract."""


# Ports

class ApplicationTools(Protocol):
    """Application tools bound to one citizen's ticket by the adapter; no method takes a citizen ID."""

    def list_department_services(self, request_id=None, time_left=None):
        """List the DepartmentService items open for application. Raises ToolUnavailableError or ToolRejectedError."""
        ...

    def get_application_form(self, form_id, request_id=None, time_left=None):
        """Get the current ApplicationForm version. Raises ToolUnavailableError or ToolRejectedError."""
        ...

    def get_required_documents(self, form_id, request_id=None, time_left=None):
        """List the RequiredDocument items of a form. Raises ToolUnavailableError or ToolRejectedError."""
        ...

    def get_citizen_profile(self, request_id=None, time_left=None):
        """Get the CitizenProfile; the account email has source account. Raises ToolUnavailableError or ToolRejectedError."""
        ...

    def get_citizen_documents(self, request_id=None, time_left=None):
        """List the DocumentStatus items, metadata only. Raises ToolUnavailableError or ToolRejectedError."""
        ...

    def save_application_draft(self, draft, request_id=None, time_left=None):
        """Save a DraftInput and return the DraftResult. Raises ToolUnavailableError or ToolRejectedError."""
        ...

    def get_application_draft(self, draft_id, request_id=None, time_left=None):
        """Get the saved ApplicationDraft. Raises ToolUnavailableError or ToolRejectedError."""
        ...

    def review_application_draft(self, draft_id, request_id=None, time_left=None):
        """Record the citizen's confirmation of a ready draft and return the DraftResult. Raises ToolUnavailableError or ToolRejectedError."""
        ...
