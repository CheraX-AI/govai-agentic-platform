"""Tests for app/agents/application_agent/selection.py with a fake chat model."""

import pytest
from application_fakes import SERVICE_ID, make_provider, make_service

from app.agents.application_agent.prompts import ModelReplyError
from app.agents.application_agent.selection import select_service
from app.llm.exceptions import LLMError

SERVICES = [make_service()]


def choose(reply, fail=False):

    # Run one selection with the model giving the reply
    provider = make_provider([reply], fail=fail)
    choice = select_service(provider, "I want a TIN", SERVICES, lambda: 20)

    return choice


def test_match_gives_the_service_id():

    choice = choose('{"decision":"match","service_id":"svc_tin"}')

    assert choice.decision == "match"
    assert choice.service_id == SERVICE_ID


def test_match_with_an_unlisted_id_raises():

    with pytest.raises(ModelReplyError):
        choose('{"decision":"match","service_id":"svc_other"}')


def test_match_without_a_service_id_raises():

    with pytest.raises(ModelReplyError):
        choose('{"decision":"match","service_id":null}')


def test_ambiguous_drops_the_service_id():

    choice = choose('{"decision":"ambiguous","service_id":"svc_tin"}')

    assert choice.decision == "ambiguous"
    assert choice.service_id is None


def test_none_decision_is_read():

    choice = choose('{"decision":"none","service_id":null}')

    assert choice.decision == "none"


def test_model_failure_raises_an_llm_error():

    with pytest.raises(LLMError):
        choose("{}", fail=True)


def test_model_sees_title_and_id_but_not_the_form_id():

    provider = make_provider(['{"decision":"none","service_id":null}'])

    select_service(provider, "I want a TIN", [make_service(form_id="private_form_id")], lambda: 20)

    text = provider.chat_model.received[0][1].content
    assert "TIN registration" in text
    assert SERVICE_ID in text
    assert "private_form_id" not in text
