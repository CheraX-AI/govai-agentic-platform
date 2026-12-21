"""The Application Agent: runs one deterministic turn of an application, from service choice to a saved draft."""

import logging

from app.agents.application_agent.answers import check_value, read_answer
from app.agents.application_agent.choices import is_cancel, is_upload_done, read_choice, read_consent
from app.agents.application_agent.mapping import (
    draft_values,
    map_form,
    missing_documents,
    pending_form_fields,
    saved_input,
    unanswered_fields,
)
from app.agents.application_agent.ports import ToolRejectedError, ToolUnavailableError
from app.agents.application_agent.prompts import ModelReplyError
from app.agents.application_agent.replies import (
    CANCELLED_REPLY,
    CHOICE_AGAIN_REPLY,
    CONSENT_AGAIN_REPLY,
    NO_SUCH_SERVICE_REPLY,
    UPLOAD_SAVED_REPLY,
    ask_fields_reply,
    choice_reply,
    consent_needed_reply,
    consent_reply,
    draft_ready_reply,
    draft_saved_reply,
    profile_review_reply,
    retry_fields_reply,
    upload_pending_reply,
    upload_steps_reply,
    which_service_reply,
)
from app.agents.application_agent.schemas import (
    ApplicationFlow,
    ApplicationTurn,
    CitizenProfile,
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

        # The upload notice without an application in progress needs no tool or model call
        if flow is None and is_upload_done(message):
            turn = self.finish(request_id, "upload_saved", UPLOAD_SAVED_REPLY)
            return turn

        # An application in progress continues at its stage
        if flow is not None:
            turn = self.continue_flow(message, flow, tools, deadline, request_id)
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

        # Saved details are read only after the citizen allows it
        service = find_service(services, choice.service_id)
        turn = self.ask_consent(service.form_id, tools, deadline, request_id)

        return turn

    def continue_flow(self, message, flow, tools, deadline, request_id):
        """Run the turn for the flow's stage: consent, choice, upload or fields."""

        # A cancel word ends the application at any stage; nothing was submitted
        if is_cancel(message):
            turn = self.finish(request_id, "cancelled", CANCELLED_REPLY)
            return turn

        # Consent: code reads yes or no; an unclear reply is asked again without any tool call
        if flow.stage == "consent":
            consent = read_consent(message)
            if consent is None:
                turn = self.finish(request_id, "consent", CONSENT_AGAIN_REPLY, flow=flow)
                return turn

            updated = changed_flow(flow, consent=consent, manual=not consent)
            turn = self.fill_form(flow.form_id, None, updated, tools, deadline, request_id)
            return turn

        # Choice: upload shows the steps, type fills the form from typed answers
        if flow.stage == "choice":
            choice = read_choice(message)
            if choice is None:
                turn = self.finish(request_id, "choice", CHOICE_AGAIN_REPLY, flow=flow)
                return turn
            if choice == "upload":
                turn = self.upload_steps(flow, tools, deadline, request_id)
                return turn

            updated = changed_flow(flow, manual=True)
            turn = self.fill_form(flow.form_id, None, updated, tools, deadline, request_id)
            return turn

        # Upload: any message checks the documents again, unless the citizen now wants to type
        if flow.stage == "upload":
            updated = flow
            if read_choice(message) == "type":
                updated = changed_flow(flow, manual=True)
            turn = self.fill_form(flow.form_id, None, updated, tools, deadline, request_id)
            return turn

        # The web app's upload notice is not an answer; the pending fields are asked again
        if flow.stage == "fields" and is_upload_done(message):
            turn = self.fill_form(flow.form_id, None, flow, tools, deadline, request_id)
            return turn

        # Fields: the message answers the pending fields
        turn = self.fill_form(flow.form_id, message, flow, tools, deadline, request_id)

        return turn

    def ask_consent(self, form_id, tools, deadline, request_id):
        """Ask once per application before any saved detail is read."""

        # The form gives the title for the question and the version for the flow
        form = call_tool(deadline, "application_form", tools.get_application_form, (form_id,), request_id)
        new = ApplicationFlow(form_id=form.form_id, form_version=form.version, stage="consent")
        turn = self.finish(request_id, "consent", consent_reply(form.title), form=form, flow=new)

        return turn

    def upload_steps(self, flow, tools, deadline, request_id):
        """Tell the citizen how to upload the documents still unconfirmed, then wait at the upload stage."""

        form = call_tool(deadline, "application_form", tools.get_application_form, (flow.form_id,), request_id)
        required = call_tool(deadline, "application_requirements", tools.get_required_documents, (flow.form_id,), request_id)
        documents = call_tool(deadline, "application_documents", tools.get_citizen_documents, (), request_id)

        # A document confirmed in the meantime needs no upload, so the form is filled now
        missing = missing_documents(required, documents)
        if not missing:
            turn = self.fill_form(flow.form_id, None, flow, tools, deadline, request_id)
            return turn

        new = stage_flow(form, flow, "upload")
        turn = self.finish(request_id, "upload_wait", upload_steps_reply(form.title, missing), form=form, flow=new)

        return turn

    def fill_form(self, form_id, message, flow, tools, deadline, request_id):
        """Fill the form from allowed saved details, read the pending answer, save the draft, and ask for what is missing."""

        # The current form and what it requires
        form = call_tool(deadline, "application_form", tools.get_application_form, (form_id,), request_id)
        required = call_tool(deadline, "application_requirements", tools.get_required_documents, (form_id,), request_id)

        # The re-map below uses the new form, and the same draft is kept
        if form.version != flow.form_version:
            extra = {"request_id": request_id, "form_id": form.form_id}
            extra.update({"old_version": flow.form_version, "new_version": form.version})
            logger.info("application form version changed", extra=extra)
        # TODO: core decides whether a draft may move to a new form version (contract C4)

        # Saved details and document status are read only with the citizen's consent
        profile = CitizenProfile()
        documents = []
        if flow.consent:
            profile = call_tool(deadline, "application_profile", tools.get_citizen_profile, (), request_id)
            documents = call_tool(deadline, "application_documents", tools.get_citizen_documents, (), request_id)

        # Field names decide the mapping in code; the model never sees a value
        mapping = map_form(form, profile)
        missing = missing_documents(required, documents)

        # Fields only a confirmed document can fill: they need consent, then an upload or a profile review
        if mapping.missing_profile:
            if not flow.consent:
                new = changed_flow(stage_flow(form, flow, "consent"), consent=None, manual=False)
                turn = self.finish(request_id, "consent", consent_needed_reply(form.title), form=form, flow=new)
                return turn
            if missing:
                new = stage_flow(form, flow, "upload")
                turn = self.finish(request_id, "upload_wait", upload_steps_reply(form.title, missing), form=form, flow=new)
                return turn

            turn = self.finish(request_id, "profile_review", profile_review_reply(form.title), form=form)
            return turn

        # Upload or type is offered once, before any field is asked, while a required document is unconfirmed
        offer = flow.consent and not flow.manual and flow.stage in ("consent", "upload")
        if offer and missing and mapping.missing_input:
            if flow.stage == "upload":
                new = stage_flow(form, flow, "upload")
                turn = self.finish(request_id, "upload_wait", upload_pending_reply(missing), form=form, flow=new)
                return turn

            new = stage_flow(form, flow, "choice")
            turn = self.finish(request_id, "choice", choice_reply(missing), form=form, flow=new)
            return turn

        # Values the citizen typed in earlier turns come back from the draft
        input_values = {}
        draft_id = flow.draft_id
        if draft_id:
            try:
                draft = call_tool(deadline, "application_draft", tools.get_application_draft, (draft_id,), request_id)
                input_values = saved_input(draft, form, mapping, check_value)

            except ToolRejectedError as error:
                # A draft core no longer has is replaced; core reuses or creates the draft for this form
                if getattr(error, "code", None) != "draft_not_found":
                    raise
                logger.info("application draft missing", extra={"request_id": request_id, "form_id": form.form_id})
                draft_id = None

        # Read the answer to the pending question
        if flow.stage == "fields" and message is not None:
            pending = pending_form_fields(mapping, flow.pending_fields)
            if pending:
                answers = self.read_pending(message, pending, deadline, request_id)

                # No answer: the citizen may be asking for another service; that one starts with its own consent
                if not answers:
                    other = self.other_service(message, form, tools, deadline, request_id)
                    if other is not None:
                        turn = self.ask_consent(other.form_id, tools, deadline, request_id)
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
            draft_id=draft_id,
            field_values=draft_values(mapping, input_values),
            missing_fields=missing_names,
        )
        # core reuses the citizen's draft for this form when no draft_id is sent, so a retried turn adds no second draft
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
            new = new_flow(form, result.draft_id, asked, flow)
            turn = self.finish(request_id, "retry", reply, form=form, flow=new, draft_id=result.draft_id)
            return turn

        # Ask for the next missing fields, a few at a time
        if unanswered:
            asked = unanswered[:MAX_FIELDS_PER_QUESTION]
            reply = ask_fields_reply(form.title, labels_of(asked))
            new = new_flow(form, result.draft_id, asked, flow)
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
                "stage": flow.stage if flow else None,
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


def new_flow(form, draft_id, fields, flow):

    # The fields stage keeps the citizen's consent and choice
    names = []
    for field in fields:
        names.append(field.name)

    new = ApplicationFlow(
        form_id=form.form_id,
        form_version=form.version,
        draft_id=draft_id,
        stage="fields",
        consent=flow.consent,
        manual=flow.manual,
        pending_fields=names,
    )

    return new


def stage_flow(form, flow, stage):

    # A waiting stage has no pending fields; the current form version and the draft are kept
    new = ApplicationFlow(
        form_id=form.form_id,
        form_version=form.version,
        draft_id=flow.draft_id,
        stage=stage,
        consent=flow.consent,
        manual=flow.manual,
    )

    return new


def changed_flow(flow, **changes):

    # Validate again, so a change can never break the stage rules
    data = flow.model_dump()
    data.update(changes)
    new = ApplicationFlow.model_validate(data)

    return new


def labels_of(fields):

    labels = []
    for field in fields:
        labels.append(field.label)

    return labels
