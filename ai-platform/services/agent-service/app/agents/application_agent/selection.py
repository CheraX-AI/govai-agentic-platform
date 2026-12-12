"""Picks the department service the citizen asks for, with one small model call that sees only service IDs and titles."""

from pydantic import ValidationError

from app.agents.application_agent.prompts import (
    ModelReplyError,
    build_service_messages,
    build_trace_config,
    read_json_object,
)
from app.agents.application_agent.schemas import ServiceChoice
from app.llm.provider import invoke_llm_in_time


# Public functions

def select_service(provider, message, services, seconds_left):
    """Choose the service the message asks for. Raises LLMError or ModelReplyError."""

    # Ask the model, within the time left
    messages = build_service_messages(message, services)
    reply = invoke_llm_in_time(provider, messages, seconds_left, config=build_trace_config("select_service"))

    # The IDs the model may choose from
    service_ids = []
    for service in services:
        service_ids.append(service.service_id)

    choice = parse_service_choice(reply, service_ids)

    return choice


def parse_service_choice(reply, service_ids):
    """Read the model's reply as a ServiceChoice; the chosen service must be listed."""

    data = read_json_object(reply)

    try:
        # Check the reply's shape
        choice = ServiceChoice.model_validate(data)

    except ValidationError:
        raise ModelReplyError("The model returned an invalid service choice") from None

    # The model must never invent a service
    if choice.decision == "match" and choice.service_id not in service_ids:
        raise ModelReplyError("The model chose an unlisted service")

    return choice
