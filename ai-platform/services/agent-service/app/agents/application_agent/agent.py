"""The Application Agent: runs one deterministic turn of an application, from service choice to a saved draft."""

import logging

from app.agents.application_agent.answers import check_value, read_answer
from app.agents.application_agent.mapping import (
    draft_values,
    map_form,
    pending_form_fields,
    saved_input,
    unanswered_fields,
    unconfirmed_documents,
)
from app.agents.application_agent.ports import ToolUnavailableError
from app.agents.application_agent.prompts import ModelReplyError
from app.agents.application_agent.replies import (
    NO_SUCH_SERVICE_REPLY,
    ask_fields_reply,
    draft_ready_reply,
    draft_saved_reply,
    profile_review_reply,
    retry_fields_reply,
    upload_documents_reply,
    which_service_reply,
)
from app.agents.application_agent.schemas import (
    ApplicationFlow,
    ApplicationTurn,
    DraftInput,
    ServiceChoice,
)
from app.agents.application_agent.selection import select_service
from app.deadline import unlimited
from app.llm.config import ENV_FILE, load_llm_settings
from app.llm.provider import create_llm_provider

logger = logging.getLogger(__name__)

APPLICATION_TEMPERATURE = 0
APPLICATION_MAX_TOKENS = 300

# Seconds kept for saving the turn and replying
SAVE_RESERVE_SECONDS = 2

# A turn makes several tool calls; with less time it would only fail part way
MIN_TURN_SECONDS = 8

MAX_FIELDS_PER_QUESTION = 3
READY_STATUSES = ("ready_for_review", "reviewed")


# Agent

class ApplicationAgent:
    """Fills an application form from confirmed values and asks only for fields the citizen may type."""

    def __init__(self, provider):

        self.provider = provider

    def handle(self, message, flow, tools, deadline=None, request_id=None):
        """Run one turn; message is the cleaned citizen message, flow an ApplicationFlow or None, tools an ApplicationTools.

        Raises ToolError when a tool fails and LLMError when the model fails.
        """

        # A turn makes several calls, so it does not start without time for them
        deadline = deadline or unlimited()
        if not deadline.allows(MIN_TURN_SECONDS):
            raise ToolUnavailableError("No time left for an application turn")

        # An application in progress continues with its own form
        if flow is not None:
            turn = self.fill_form(flow.form_id, message, flow, tools, deadline, request_id)
            return turn

        # A new application starts from the services the citizen may apply for
        services = call_tool(deadline, "application_services", tools.list_department_services, (), request_id)
        if not services:
            turn = self.finish(request_id, "no_service", NO_SUCH_SERVICE_REPLY)
            return turn

        # The model sees service IDs and titles only; an unclear choice asks which service
        choice = self.choose_service(message, services, deadline, request_id)
        if choice.decision == "none":
            turn = self.finish(request_id, "no_service", NO_SUCH_SERVICE_REPLY)
            return turn
        if choice.decision == "ambiguous":
            turn = self.finish(request_id, "which_service", which_service_reply(services))
            return turn

        service = find_service(services, choice.service_id)
        turn = self.fill_form(service.form_id, message, None, tools, deadline, request_id)

        return turn

    def fill_form(self, form_id, message, flow, tools, deadline, request_id):
        """Fill the form from the profile, read the pending answer, save the draft, and ask for what is missing."""

        # The current form and what it requires
        form = call_tool(deadline, "application_form", tools.get_application_form, (form_id,), request_id)
        required = call_tool(deadline, "application_requirements", tools.get_required_documents, (form_id,), request_id)

        # The re-map below uses the new form, and the same draft is kept
        if flow is not None and form.version != flow.form_version:
            extra = {"request_id": request_id, "form_id": form.form_id}
            extra.update({"old_version": flow.form_version, "new_version": form.version})
            logger.info("application form version changed", extra=extra)
        # TODO: core decides whether a draft may move to a new form version (contract C4)

        # The citizen's confirmed values and document status
        profile = call_tool(deadline, "application_profile", tools.get_citizen_profile, (), request_id)
        documents = call_tool(deadline, "application_documents", tools.get_citizen_documents, (), request_id)

        # Identity values are never asked in chat, so unconfirmed documents stop the turn
        missing_types = unconfirmed_documents(required, documents)
        if missing_types:
            # One item per missing type, in the form's order
            missing_documents = []
            listed = []
            for item in required:
                if item.document_type in missing_types and item.document_type not in listed:
                    missing_documents.append(item)
                    listed.append(item.document_type)

            reply = upload_documents_reply(form.title, missing_documents)
            turn = self.finish(request_id, "upload_documents", reply, form=form)
            return turn

        mapping = map_form(form, profile)
        if mapping.missing_profile:
            turn = self.finish(request_id, "profile_review", profile_review_reply(form.title), form=form)
            return turn

        # Values the citizen typed in earlier turns come back from the draft
        input_values = {}
        if flow is not None and flow.draft_id:
            draft = call_tool(deadline, "application_draft", tools.get_application_draft, (flow.draft_id,), request_id)
            input_values = saved_input(draft, form, mapping, check_value)

        # Read the answer to the pending question
        if flow is not None:
            pending = pending_form_fields(mapping, flow.pending_fields)
            if pending:
                answers = self.read_pending(message, pending, deadline, request_id)

                # No answer: the citizen may be asking for another service; a restart cannot loop back here
                if not answers:
                    other = self.other_service(message, form, tools, deadline, request_id)
                    if other is not None:
                        turn = self.fill_form(other.form_id, message, None, tools, deadline, request_id)
                        return turn

                # New answers win over the carried values
                for name, value in answers.items():
                    input_values[name] = value

        # Save the draft with everything known; core validates it against the form
        unanswered = unanswered_fields(mapping, input_values)
        missing_names = []
        for field in unanswered:
            missing_names.append(field.name)

        draft = DraftInput(
            form_id=form.form_id,
            form_version=form.version,
            draft_id=flow.draft_id if flow is not None else None,
            field_values=draft_values(mapping, input_values),
            missing_fields=missing_names,
        )
        # TODO: core should update the citizen's open draft for this form, so a retried first turn does not create a second one (contract C4)
        result = call_tool(deadline, "application_save", tools.save_application_draft, (draft,), request_id)

        # The citizen can fix only what the citizen typed; any other error needs a profile review
        retry_names = []
        other_errors = 0
        for error in result.validation_errors:
            if error.field in input_values:
                retry_names.append(error.field)
            else:
                other_errors += 1

        retry = []
        for field in form.fields:
            if field.name in retry_names:
                retry.append(field)

        if other_errors > 0:
            reply = profile_review_reply(form.title)
            turn = self.finish(request_id, "profile_review", reply, form=form, draft_id=result.draft_id)
            return turn

        # Ask again for typed values core refused
        if retry:
            asked = retry[:MAX_FIELDS_PER_QUESTION]
            reply = retry_fields_reply(form.title, labels_of(asked))
            new = new_flow(form, result.draft_id, asked)
            turn = self.finish(request_id, "retry", reply, form=form, flow=new, draft_id=result.draft_id)
            return turn

        # Ask for the next missing fields, a few at a time
        if unanswered:
            asked = unanswered[:MAX_FIELDS_PER_QUESTION]
            reply = ask_fields_reply(form.title, labels_of(asked))
            new = new_flow(form, result.draft_id, asked)
            turn = self.finish(request_id, "asked", reply, form=form, flow=new, draft_id=result.draft_id)
            return turn

        # Nothing is left to ask, so the flow ends
        if result.status in READY_STATUSES:
            turn = self.finish(request_id, "draft_ready", draft_ready_reply(form.title), form=form, draft_id=result.draft_id)
            return turn

        turn = self.finish(request_id, "draft_saved", draft_saved_reply(form.title), form=form, draft_id=result.draft_id)

        return turn

    # Helper methods

    def choose_service(self, message, services, deadline, request_id):

        with deadline.step("application_select"):
            try:
                # One small model call over service IDs and titles
                choice = select_service(self.provider, message, services, seconds_left(deadline))

            except ModelReplyError as error:
                # Asking which service is the safe answer
                logger.warning(
                    "application model reply invalid",
                    extra={"request_id": request_id, "step": "select_service", "error_type": type(error).__name__},
                )
                choice = ServiceChoice(decision="ambiguous")

        return choice

    def read_pending(self, message, fields, deadline, request_id):

        with deadline.step("application_answer"):
            try:
                # Code parsers first; a model call only when needed
                answers = read_answer(message, fields, self.provider, seconds_left(deadline))

            except ModelReplyError as error:
                logger.warning(
                    "application model reply invalid",
                    extra={"request_id": request_id, "step": "read_answer", "error_type": type(error).__name__},
                )
                answers = {}

        # Counts only, never the values
        logger.info("application answer read", extra={"request_id": request_id, "pending": len(fields), "read": len(answers)})

        return answers

    def other_service(self, message, form, tools, deadline, request_id):

        # The service the citizen now asks for, when it is not the current one
        services = call_tool(deadline, "application_services", tools.list_department_services, (), request_id)
        choice = self.choose_service(message, services, deadline, request_id)
        if choice.decision != "match":
            return None

        service = find_service(services, choice.service_id)
        if service.form_id == form.form_id:
            return None

        logger.info("application service changed", extra={"request_id": request_id, "form_id": service.form_id})

        return service

    def finish(self, request_id, outcome, reply, form=None, flow=None, draft_id=None):

        turn = ApplicationTurn(reply=reply, outcome=outcome, flow=flow, draft_id=draft_id)

        # Fixed values and counts only; never the message, values, labels, titles or the reply
        logger.info(
            "application turn finished",
            extra={
                "request_id": request_id,
                "outcome": outcome,
                "form_id": form.form_id if form else None,
                "form_version": form.version if form else None,
                "pending": len(flow.pending_fields) if flow else 0,
            },
        )

        return turn


# Public functions

def create_application_agent(env_file=ENV_FILE):
    """Build the Application Agent with its own Azure OpenAI client from .env: temperature 0 and short replies."""

    settings = load_llm_settings(env_file=env_file)
    settings = settings.model_copy(update={"temperature": APPLICATION_TEMPERATURE, "max_tokens": APPLICATION_MAX_TOKENS})
    provider = create_llm_provider(settings)
    agent = ApplicationAgent(provider)

    return agent


# Helper functions

def call_tool(deadline, step, method, arguments, request_id):

    # Each call gets the time left, minus the reserve for saving the turn
    with deadline.step(step):
        result = method(*arguments, request_id=request_id, time_left=deadline.remaining() - SAVE_RESERVE_SECONDS)

    return result


def seconds_left(deadline):

    def left():

        seconds = deadline.remaining() - SAVE_RESERVE_SECONDS

        return seconds

    return left


def find_service(services, service_id):

    # The ID is always listed, because parse_service_choice checked it
    for service in services:
        if service.service_id == service_id:
            return service

    raise ToolUnavailableError("Chosen service is not listed")


def new_flow(form, draft_id, fields):

    names = []
    for field in fields:
        names.append(field.name)

    flow = ApplicationFlow(form_id=form.form_id, form_version=form.version, draft_id=draft_id, pending_fields=names)

    return flow


def labels_of(fields):

    labels = []
    for field in fields:
        labels.append(field.label)

    return labels
