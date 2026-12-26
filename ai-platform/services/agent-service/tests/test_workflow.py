"""Tests for app/agents/orchestrator/workflow.py with fake agents and router; memory runs on the
in-memory checkpointer.
"""

import uuid

import pytest
from fake_checkpointer import FakeCheckpointer
from langchain_core.messages import AIMessage, HumanMessage

from app.agents.knowledge_agent.schemas import KnowledgeAnswer
from app.agents.orchestrator.constants import (
    ASSISTANT_UNAVAILABLE_REPLY,
    CONTEXT_UPDATE_NODE,
    FAILURE_INVALID_QUESTION,
    FAILURE_UNAVAILABLE,
    INPUT_VALIDATION_NODE,
    INTENT_NODE,
    INVALID_QUESTION_REPLY,
    KNOWLEDGE_AGENT_NODE,
    REMEMBER_NODE,
    ROUTE_KNOWLEDGE,
    ROUTE_SMALL_TALK,
    ROUTER_NODE,
    SUMMARIZE_NODE,
)
from app.agents.orchestrator.prompts import ROUTE_DESCRIPTIONS
from app.agents.orchestrator.small_talk import SmallTalkAnswer
from app.agents.orchestrator.workflow import build_graph
from app.agents.validation import (
    EMPTY_QUESTION_REPLY,
    LONG_QUESTION_REPLY,
    InvalidQuestionError,
)
from app.context.models import ContextUpdate
from app.context.summarizer import SUMMARY_TIMEOUT_SECONDS
from app.deadline import Deadline
from app.intent.models import (
    INTENT_CHAT,
    INTENT_CLARIFY,
    INTENT_SERVICE_REQUEST,
    IntentDecision,
)
from app.intent.router import INTENT_TIMEOUT_SECONDS, IntentError
from app.llm.exceptions import LLMTimeoutError
from app.memory.config import DEFAULT_MAX_TURNS
from app.memory.errors import MemoryUnavailableError
from app.memory.window import (
    SUMMARY_BATCH_TURNS,
    SUMMARY_PENDING_TURNS,
    question_message,
    turn_id_of,
)
from app.tools.knowledge_rag_client import (
    KnowledgeServiceRequestError,
    KnowledgeServiceUnavailableError,
)

# Fakes


class FakeKnowledgeAgent:
    """Answers like KnowledgeAgent.answer, or raises the given errors in turn, and records each
    call.
    """

    def __init__(self, error=None, errors=()):

        self.errors = list(errors) if errors else [error]
        self.calls = []

    def answer(
        self,
        question,
        request_id=None,
        history=(),
        context=None,
        deadline=None,
        search_query=None,
    ):

        self.calls.append(
            {
                "question": question,
                "request_id": request_id,
                "history": list(history),
                "context": context,
                "deadline": deadline,
                "search_query": search_query,
            }
        )

        # The next error, or the last one again; None means answer

        error = self.errors.pop(0) if len(self.errors) > 1 else self.errors[0]
        if error is not None:
            raise error

        answer = KnowledgeAnswer(
            answer=f"Answer to: {question}",
            scope="govai_documents",
            prompt_version="v2",
        )

        return answer


def ask(graph, question, config=None):

    # Send one citizen message through the graph

    result = graph.invoke({"messages": [HumanMessage(content=question)]}, config=config)

    return result


# Graph


def test_graph_has_the_knowledge_agent_node():

    graph = build_graph(FakeKnowledgeAgent())

    assert KNOWLEDGE_AGENT_NODE in graph.get_graph().nodes


def test_reply_is_added_to_the_chat():

    result = ask(build_graph(FakeKnowledgeAgent()), "Synthetic question?")

    messages = result["messages"]
    assert len(messages) == 2
    assert isinstance(messages[-1], AIMessage)
    assert messages[-1].content == "Answer to: Synthetic question?"


def test_full_answer_is_kept_in_the_state():

    result = ask(build_graph(FakeKnowledgeAgent()), "Synthetic question?")

    answer = result["knowledge_answer"]
    assert answer["answer"] == "Answer to: Synthetic question?"
    assert answer["scope"] == "govai_documents"
    assert answer["prompt_version"] == "v2"


def test_latest_question_is_answered():

    agent = FakeKnowledgeAgent()
    graph = build_graph(agent)

    graph.invoke(
        {
            "messages": [
                HumanMessage(content="First question?"),
                AIMessage(content="First answer."),
                HumanMessage(content="Second question?"),
            ]
        }
    )

    assert agent.calls[0]["question"] == "Second question?"


def test_request_id_comes_from_the_run_metadata():

    agent = FakeKnowledgeAgent()

    ask(
        build_graph(agent),
        "Synthetic question?",
        config={"metadata": {"request_id": "abc123"}},
    )

    assert agent.calls[0]["request_id"] == "abc123"


# Errors


def test_unavailable_knowledge_service_gives_a_safe_reply():

    agent = FakeKnowledgeAgent(
        error=KnowledgeServiceUnavailableError("ChromaDB is not reachable")
    )

    result = ask(build_graph(agent), "Synthetic question?")

    assert result["messages"][-1].content == ASSISTANT_UNAVAILABLE_REPLY
    assert "ChromaDB" not in result["messages"][-1].content
    assert result["knowledge_answer"] is None


def test_llm_failure_gives_a_safe_reply():

    agent = FakeKnowledgeAgent(
        error=LLMTimeoutError("The LLM provider did not respond in time")
    )

    result = ask(build_graph(agent), "Synthetic question?")

    assert result["messages"][-1].content == ASSISTANT_UNAVAILABLE_REPLY


def test_unsearchable_question_gets_its_reply_not_the_unavailable_message():

    # e.g. "x?": the citizen is told how to ask, not that the assistant is down

    agent = FakeKnowledgeAgent(error=InvalidQuestionError(LONG_QUESTION_REPLY))

    result = ask(build_graph(agent), "x?")

    assert result["messages"][-1].content == LONG_QUESTION_REPLY
    assert result["knowledge_answer"] is None


def test_conversation_without_a_question_asks_for_one():

    # Only an assistant message: there is nothing to answer

    graph = build_graph(FakeKnowledgeAgent())

    result = graph.invoke({"messages": [AIMessage(content="Hello")]})

    assert result["messages"][-1].content == EMPTY_QUESTION_REPLY


# Failure reason


def test_answer_has_no_failure():

    result = ask(build_graph(FakeKnowledgeAgent()), "Synthetic question?")

    assert result["failure"] is None


def test_unavailable_service_is_marked_as_unavailable():

    agent = FakeKnowledgeAgent(error=KnowledgeServiceUnavailableError("down"))

    result = ask(build_graph(agent), "Synthetic question?")

    assert result["failure"] == FAILURE_UNAVAILABLE


def test_invalid_question_is_marked_as_invalid():

    agent = FakeKnowledgeAgent(error=InvalidQuestionError(LONG_QUESTION_REPLY))

    result = ask(build_graph(agent), "x?")

    assert result["failure"] == FAILURE_INVALID_QUESTION


# Memory


def memory_saver():

    # An in-memory checkpointer with the real encrypting serializer

    saver = FakeCheckpointer()

    return saver


def ask_in(graph, conversation_id, question):

    # Send one citizen message in a remembered conversation, saved when the run ends

    config = {"configurable": {"thread_id": conversation_id}}
    result = graph.invoke(
        {"messages": [HumanMessage(content=question)]}, config=config, durability="exit"
    )

    return result


def remembered(graph, conversation_id):

    # The message texts saved for the conversation

    state = graph.get_state({"configurable": {"thread_id": conversation_id}})
    texts = []
    for message in state.values.get("messages", []):
        texts.append(message.content)

    return texts


def test_greeting_goes_to_the_knowledge_agent():

    agent = FakeKnowledgeAgent()

    result = ask(build_graph(agent), "Hello!")

    assert result["reply"].content == "Answer to: Hello!"
    assert result["failure"] is None
    assert len(agent.calls) == 1


def test_greeting_is_remembered_like_an_answered_turn():

    agent = FakeKnowledgeAgent()
    graph = build_graph(agent, memory_saver())

    ask_in(graph, "c1", "Good morning")
    ask_in(graph, "c1", "How do I renew my passport?")

    history = agent.calls[1]["history"]
    assert next(message.content for message in history) == "Good morning"
    assert remembered(graph, "c1")[-1] == "Answer to: How do I renew my passport?"


def test_remember_node_is_added_only_with_memory():

    assert REMEMBER_NODE not in build_graph(FakeKnowledgeAgent()).get_graph().nodes
    assert (
        REMEMBER_NODE
        in build_graph(FakeKnowledgeAgent(), memory_saver()).get_graph().nodes
    )


def test_reply_is_in_the_state():

    result = ask(build_graph(FakeKnowledgeAgent()), "Synthetic question?")

    assert result["reply"].content == "Answer to: Synthetic question?"


def test_second_question_sees_the_first_turn():

    agent = FakeKnowledgeAgent()
    graph = build_graph(agent, memory_saver())

    ask_in(graph, "c1", "First question?")
    ask_in(graph, "c1", "What about it?")

    history = agent.calls[1]["history"]
    assert [message.content for message in history] == [
        "First question?",
        "Answer to: First question?",
    ]
    assert agent.calls[1]["question"] == "What about it?"


def test_conversations_do_not_share_memory():

    agent = FakeKnowledgeAgent()
    graph = build_graph(agent, memory_saver())

    ask_in(graph, "c1", "First question?")
    ask_in(graph, "c2", "Other question?")

    assert agent.calls[1]["history"] == []


def test_failed_turn_is_not_remembered():

    agent = FakeKnowledgeAgent(errors=[KnowledgeServiceUnavailableError("down"), None])
    graph = build_graph(agent, memory_saver())

    failed = ask_in(graph, "c1", "First question?")
    ask_in(graph, "c1", "First question?")

    # The citizen still gets the safe reply, but memory holds only the answered retry

    assert failed["reply"].content == ASSISTANT_UNAVAILABLE_REPLY
    assert agent.calls[1]["history"] == []
    assert remembered(graph, "c1") == ["First question?", "Answer to: First question?"]


def test_invalid_question_is_not_remembered():

    agent = FakeKnowledgeAgent(errors=[InvalidQuestionError(LONG_QUESTION_REPLY), None])
    graph = build_graph(agent, memory_saver())

    ask_in(graph, "c1", "x?")

    assert remembered(graph, "c1") == []


def test_repeated_question_is_remembered_once():

    graph = build_graph(FakeKnowledgeAgent(), memory_saver())

    ask_in(graph, "c1", "Same question?")
    ask_in(graph, "c1", "Same question?")

    assert remembered(graph, "c1") == ["Same question?", "Answer to: Same question?"]


def test_memory_keeps_only_the_last_turns():

    graph = build_graph(FakeKnowledgeAgent(), memory_saver(), max_turns=2)

    for number in range(4):
        ask_in(graph, "c1", f"Question {number}?")

    assert remembered(graph, "c1") == [
        "Question 2?",
        "Answer to: Question 2?",
        "Question 3?",
        "Answer to: Question 3?",
    ]


def test_no_chat_text_is_stored_unencrypted():

    saver = memory_saver()
    graph = build_graph(FakeKnowledgeAgent(), saver)
    ask_in(graph, "c1", "Synthetic secret question?")

    stored = saver.stored_bytes()
    assert stored
    for value in stored:
        assert b"Synthetic secret" not in value


def test_one_checkpoint_is_saved_per_run():

    saver = memory_saver()
    graph = build_graph(FakeKnowledgeAgent(), saver)

    ask_in(graph, "c1", "First question?")
    ask_in(graph, "c1", "Second question?")

    assert saver.checkpoint_count("c1") == 2


# Conversation context


class FakeContextExtractor:
    """Returns the scripted update for each message (an exception is raised), and records each
    call.
    """

    def __init__(self, updates):

        self.updates = updates
        self.calls = []

    def extract(self, previous, question, previous_question=None, timeout=None):

        self.calls.append(
            {
                "previous": previous,
                "question": question,
                "previous_question": previous_question,
            }
        )
        update = self.updates.get(question, {})
        if isinstance(update, Exception):
            raise update

        return ContextUpdate(**update)


PASSPORT_UPDATES = {
    "How do I renew my passport?": {
        "active_service": "passport renewal",
        "user_intent": "procedure",
    },
    "What does it cost for a child?": {
        "user_intent": "fees",
        "task_context": {"applicant_type": "minor"},
        "search_query": "passport renewal fee for a child",
    },
    "And for a driving licence?": {"active_service": "driving licence"},
    "No, I meant the documents": {"user_intent": "required_documents"},
    "Something else entirely?": {
        "new_topic": True,
        "user_intent": "general_information",
    },
}


def context_graph(agent, updates=PASSPORT_UPDATES, saver=None):

    # A remembering graph with the context node

    extractor = FakeContextExtractor(updates)
    graph = build_graph(
        agent,
        saver if saver is not None else memory_saver(),
        context_extractor=extractor,
    )

    return graph, extractor


def test_context_node_is_added_only_with_memory_and_an_extractor():

    extractor = FakeContextExtractor({})

    assert (
        CONTEXT_UPDATE_NODE
        not in build_graph(FakeKnowledgeAgent(), context_extractor=extractor)
        .get_graph()
        .nodes
    )
    assert (
        CONTEXT_UPDATE_NODE
        not in build_graph(FakeKnowledgeAgent(), memory_saver()).get_graph().nodes
    )
    assert (
        CONTEXT_UPDATE_NODE in context_graph(FakeKnowledgeAgent())[0].get_graph().nodes
    )


def test_context_is_updated_across_turns_and_given_to_the_agent():

    agent = FakeKnowledgeAgent()
    graph, _ = context_graph(agent)

    ask_in(graph, "c1", "How do I renew my passport?")
    result = ask_in(graph, "c1", "What does it cost for a child?")

    # The agent gets the context including what the question itself said

    context = agent.calls[1]["context"]
    assert context.active_service == "passport renewal"
    assert context.user_intent == "fees"
    assert context.task_context == {"applicant_type": "minor"}
    assert result["context"] == context.model_dump()


def test_service_change_and_intent_correction_update_the_context():

    agent = FakeKnowledgeAgent()
    graph, _ = context_graph(agent)

    for question in [
        "How do I renew my passport?",
        "What does it cost for a child?",
        "And for a driving licence?",
    ]:
        ask_in(graph, "c1", question)
    result = ask_in(graph, "c1", "No, I meant the documents")

    assert agent.calls[2]["context"].task_context == {}
    assert result["context"] == {
        "active_service": "driving licence",
        "user_intent": "required_documents",
        "task_context": {},
        "conversation_summary": None,
        "summarized_through_turn_id": None,
    }


def test_new_topic_clears_the_context():

    graph, _ = context_graph(FakeKnowledgeAgent())

    ask_in(graph, "c1", "How do I renew my passport?")
    result = ask_in(graph, "c1", "Something else entirely?")

    assert result["context"] == {
        "active_service": None,
        "user_intent": "general_information",
        "task_context": {},
        "conversation_summary": None,
        "summarized_through_turn_id": None,
    }


def test_failed_context_update_keeps_the_context_and_still_answers():

    updates = {
        **PASSPORT_UPDATES,
        "What does it cost for a child?": LLMTimeoutError("slow"),
    }
    agent = FakeKnowledgeAgent()
    graph, _ = context_graph(agent, updates)

    ask_in(graph, "c1", "How do I renew my passport?")
    result = ask_in(graph, "c1", "What does it cost for a child?")

    assert result["failure"] is None
    assert result["context"]["active_service"] == "passport renewal"
    assert result["context"]["user_intent"] == "procedure"


def test_greeting_and_invalid_message_make_no_context_call():

    graph, extractor = context_graph(FakeKnowledgeAgent())

    ask_in(graph, "c1", "hi")
    ask_in(graph, "c1", "   ")

    assert extractor.calls == []


def test_extractor_gets_the_previous_context():

    graph, extractor = context_graph(FakeKnowledgeAgent())

    ask_in(graph, "c1", "How do I renew my passport?")
    ask_in(graph, "c1", "What does it cost for a child?")

    assert extractor.calls[0]["previous"].is_empty()
    assert extractor.calls[1]["previous"].active_service == "passport renewal"


def test_restored_context_is_used_when_the_checkpoint_is_rebuilt():

    agent = FakeKnowledgeAgent()
    saver = memory_saver()
    graph, _ = context_graph(agent, saver=saver)

    # The checkpoint is gone; the service sends the turns and the stored context instead

    saver.delete_thread("c1")
    restored = {
        "active_service": "passport renewal",
        "user_intent": "fees",
        "task_context": {},
    }
    config = {"configurable": {"thread_id": "c1"}}
    graph.invoke(
        {
            "messages": [HumanMessage(content="Is it faster online?")],
            "context": restored,
        },
        config=config,
        durability="exit",
    )

    assert agent.calls[0]["context"].active_service == "passport renewal"
    assert agent.calls[0]["context"].user_intent == "fees"


def test_context_is_stored_encrypted():

    saver = memory_saver()
    graph, _ = context_graph(FakeKnowledgeAgent(), saver=saver)
    ask_in(graph, "c1", "How do I renew my passport?")

    for value in saver.stored_bytes():
        assert b"passport renewal" not in value


# Search query


def test_rewritten_query_reaches_the_agent_and_the_question_is_unchanged():

    agent = FakeKnowledgeAgent()
    graph, _ = context_graph(agent)

    ask_in(graph, "c1", "How do I renew my passport?")
    ask_in(graph, "c1", "What does it cost for a child?")

    # Only the search gets the rewritten query; the agent still answers the citizen's words

    assert agent.calls[0]["search_query"] is None
    assert agent.calls[1]["search_query"] == "passport renewal fee for a child"
    assert agent.calls[1]["question"] == "What does it cost for a child?"


def test_extractor_gets_the_previous_question():

    graph, extractor = context_graph(FakeKnowledgeAgent())

    ask_in(graph, "c1", "How do I renew my passport?")
    ask_in(graph, "c1", "What does it cost for a child?")

    assert extractor.calls[0]["previous_question"] is None
    assert extractor.calls[1]["previous_question"] == "How do I renew my passport?"


def test_service_switch_searches_the_new_service():

    updates = {
        **PASSPORT_UPDATES,
        "And for a driving licence?": {
            "active_service": "driving licence",
            "search_query": "driving licence renewal fee",
        },
    }
    agent = FakeKnowledgeAgent()
    graph, _ = context_graph(agent, updates)

    ask_in(graph, "c1", "How do I renew my passport?")
    ask_in(graph, "c1", "What does it cost for a child?")
    ask_in(graph, "c1", "And for a driving licence?")

    assert agent.calls[2]["search_query"] == "driving licence renewal fee"
    assert agent.calls[2]["context"].active_service == "driving licence"


def test_failed_context_update_gives_no_search_query():

    updates = {
        **PASSPORT_UPDATES,
        "What does it cost for a child?": LLMTimeoutError("slow"),
    }
    agent = FakeKnowledgeAgent()
    graph, _ = context_graph(agent, updates)

    ask_in(graph, "c1", "How do I renew my passport?")
    result = ask_in(graph, "c1", "What does it cost for a child?")

    # The agent falls back to its own search text

    assert result["failure"] is None
    assert agent.calls[1]["search_query"] is None


def test_skipped_context_update_gives_no_search_query():

    agent = FakeKnowledgeAgent()
    graph, extractor = context_graph(agent)

    ask_with_deadline(graph, "c1", "What does it cost for a child?", 10)

    assert extractor.calls == []
    assert agent.calls[0]["search_query"] is None


def test_graph_without_memory_gives_no_search_query():

    agent = FakeKnowledgeAgent()

    ask(build_graph(agent), "What does it cost for a child?")

    assert agent.calls[0]["search_query"] is None


def test_search_query_from_an_earlier_turn_is_not_reused():

    agent = FakeKnowledgeAgent()
    graph, _ = context_graph(agent)

    # A greeting skips the extractor, and the next update has no query of its own

    ask_in(graph, "c1", "How do I renew my passport?")
    ask_in(graph, "c1", "What does it cost for a child?")
    ask_in(graph, "c1", "ok")
    ask_in(graph, "c1", "No, I meant the documents")

    assert agent.calls[1]["search_query"] == "passport renewal fee for a child"
    assert agent.calls[2]["search_query"] is None
    assert agent.calls[3]["search_query"] is None


def test_search_query_is_cleared_before_saving():

    saver = memory_saver()
    graph, _ = context_graph(FakeKnowledgeAgent(), saver=saver)

    ask_in(graph, "c1", "How do I renew my passport?")
    ask_in(graph, "c1", "What does it cost for a child?")

    state = graph.get_state({"configurable": {"thread_id": "c1"}})
    assert state.values.get("clarified_query") is None
    for value in saver.stored_bytes():
        assert b"fee for a child" not in value


def test_search_query_is_saved_as_a_message_when_the_run_fails():

    updates = {
        "Synthetic failing question?": {
            "search_query": "synthetic failing search words"
        }
    }
    saver = memory_saver()
    graph, _ = context_graph(
        FakeKnowledgeAgent(error=RuntimeError("crash")), updates, saver
    )

    # The agent crashes after the context node; the checkpoint is still saved when the run exits

    with pytest.raises(RuntimeError):
        ask_in(graph, "c1", "Synthetic failing question?")

    # A message is stored by the encrypting serializer; a str would be stored as plain text by
    # PostgreSQL

    saved = saver.get_tuple({"configurable": {"thread_id": "c1"}})
    assert saved is not None
    query = saved.checkpoint["channel_values"]["clarified_query"]
    assert isinstance(query, HumanMessage)
    assert query.content == "synthetic failing search words"
    for value in saver.stored_bytes():
        assert b"synthetic failing search words" not in value


# Summary of older turns


class FakeSummarizer:
    """Summarizes by listing the questions (or raises the queued errors in turn), and records each
    call.
    """

    def __init__(self, errors=()):

        self.errors = list(errors)
        self.calls = []

    def summarize(self, previous_summary, turns, timeout=None):

        questions = []
        for turn in turns:
            questions.append(turn[0].content)
        self.calls.append(
            {"previous": previous_summary, "questions": questions, "timeout": timeout}
        )

        error = self.errors.pop(0) if self.errors else None
        if error is not None:
            raise error

        summary = f"Summary of: {', '.join(questions)}"
        if previous_summary:
            summary = f"{previous_summary} {summary}"

        return summary


def summary_graph(agent=None, summarizer=None, saver=None, max_turns=DEFAULT_MAX_TURNS):

    # A remembering graph with the summarize node

    agent = agent if agent is not None else FakeKnowledgeAgent()
    summarizer = summarizer if summarizer is not None else FakeSummarizer()
    graph = build_graph(
        agent,
        saver if saver is not None else memory_saver(),
        max_turns,
        summarizer=summarizer,
    )

    return graph, agent, summarizer


def ask_turns(graph, conversation_id, first, count):

    # Questions numbered from first, each with its own turn ID as the API sends them; returns the
    # IDs

    turn_ids = []
    config = {"configurable": {"thread_id": conversation_id}}
    for number in range(first, first + count):
        turn_id = str(uuid.uuid4())
        graph.invoke(
            {"messages": [question_message(f"Q{number}?", turn_id)]},
            config=config,
            durability="exit",
        )
        turn_ids.append(turn_id)

    return turn_ids


def remembered_questions(graph, conversation_id):

    # The questions memory holds, oldest first

    state = graph.get_state({"configurable": {"thread_id": conversation_id}})
    questions = []
    for message in state.values.get("messages", []):
        if isinstance(message, HumanMessage):
            questions.append(message.content)

    return questions


def saved_context(graph, conversation_id):

    state = graph.get_state({"configurable": {"thread_id": conversation_id}})
    context = state.values.get("context") or {}

    return context


def numbered(first, last):

    # The question texts Q<first>? to Q<last - 1>?

    questions = []
    for number in range(first, last):
        questions.append(f"Q{number}?")

    return questions


def test_summarize_node_is_added_only_with_memory_and_a_summarizer():

    assert (
        SUMMARIZE_NODE
        not in build_graph(FakeKnowledgeAgent(), summarizer=FakeSummarizer())
        .get_graph()
        .nodes
    )
    assert (
        SUMMARIZE_NODE
        not in build_graph(FakeKnowledgeAgent(), memory_saver()).get_graph().nodes
    )
    assert SUMMARIZE_NODE in summary_graph()[0].get_graph().nodes


def test_no_summary_until_five_turns_are_beyond_the_window():

    graph, agent, summarizer = summary_graph()

    ask_turns(graph, "c1", 0, DEFAULT_MAX_TURNS + SUMMARY_BATCH_TURNS - 1)

    # Every unsummarized older turn stays in memory and reaches the Knowledge Agent

    assert summarizer.calls == []
    assert len(remembered_questions(graph, "c1")) == 19
    assert len(agent.calls[-1]["history"]) == 2 * 18


def test_conversation_beyond_15_turns_folds_the_oldest_five_into_the_summary():

    graph, _, summarizer = summary_graph()

    turn_ids = ask_turns(graph, "c1", 0, 20)

    context = saved_context(graph, "c1")
    assert summarizer.calls == [
        {
            "previous": None,
            "questions": numbered(0, 5),
            "timeout": SUMMARY_TIMEOUT_SECONDS,
        }
    ]
    assert remembered_questions(graph, "c1") == numbered(5, 20)
    assert context["conversation_summary"] == "Summary of: Q0?, Q1?, Q2?, Q3?, Q4?"
    assert context["summarized_through_turn_id"] == turn_ids[4]


def test_knowledge_agent_gets_the_summary_after_it_is_made():

    graph, agent, _ = summary_graph()

    ask_turns(graph, "c1", 0, 21)

    assert (
        agent.calls[-1]["context"].conversation_summary
        == "Summary of: Q0?, Q1?, Q2?, Q3?, Q4?"
    )
    assert agent.calls[-1]["history"][0].content == "Q5?"


def test_summary_is_updated_incrementally_batch_by_batch():

    graph, _, summarizer = summary_graph()

    turn_ids = ask_turns(graph, "c1", 0, 25)

    context = saved_context(graph, "c1")
    assert len(summarizer.calls) == 2
    assert summarizer.calls[1]["previous"] == "Summary of: Q0?, Q1?, Q2?, Q3?, Q4?"
    assert summarizer.calls[1]["questions"] == numbered(5, 10)
    assert (
        context["conversation_summary"]
        == "Summary of: Q0?, Q1?, Q2?, Q3?, Q4? Summary of: Q5?, Q6?, Q7?, Q8?, Q9?"
    )
    assert context["summarized_through_turn_id"] == turn_ids[9]
    assert remembered_questions(graph, "c1") == numbered(10, 25)


def test_no_turn_is_summarized_twice():

    graph, _, summarizer = summary_graph(max_turns=2)

    ask_turns(graph, "c1", 0, 40)

    summarized = []
    for call in summarizer.calls:
        summarized.extend(call["questions"])
    assert len(summarizer.calls) == 7
    assert summarized == numbered(0, 35)


def test_failed_summary_keeps_memory_and_the_next_turn_retries():

    summarizer = FakeSummarizer(errors=[LLMTimeoutError("slow")])
    graph, _, _ = summary_graph(summarizer=summarizer)

    ask_turns(graph, "c1", 0, 20)

    # Nothing changed: the five turns are still in memory and there is no summary

    assert remembered_questions(graph, "c1") == numbered(0, 20)
    assert saved_context(graph, "c1").get("conversation_summary") is None

    ask_turns(graph, "c1", 20, 1)

    assert summarizer.calls[1]["questions"] == numbered(0, 5)
    assert (
        saved_context(graph, "c1")["conversation_summary"]
        == "Summary of: Q0?, Q1?, Q2?, Q3?, Q4?"
    )
    assert remembered_questions(graph, "c1") == numbered(5, 21)


def test_summary_that_keeps_failing_cannot_grow_memory_without_bound():

    summarizer = FakeSummarizer(errors=[LLMTimeoutError("slow")] * 100)
    graph, _, _ = summary_graph(summarizer=summarizer, max_turns=2)

    ask_turns(graph, "c1", 0, 30)

    assert len(remembered_questions(graph, "c1")) == 2 + SUMMARY_PENDING_TURNS


def test_failed_answer_makes_no_summary():

    agent = FakeKnowledgeAgent(
        errors=[None] * 6 + [KnowledgeServiceUnavailableError("down")]
    )
    graph, _, summarizer = summary_graph(agent=agent, max_turns=2)

    ask_turns(graph, "c1", 0, 7)

    # Six answered turns are one short of a batch beyond the window; the failed seventh is not
    # counted

    assert summarizer.calls == []
    assert remembered_questions(graph, "c1") == numbered(0, 6)


def test_summary_is_kept_when_a_new_topic_starts():

    extractor = FakeContextExtractor(
        {"Q20?": {"new_topic": True, "user_intent": "general_information"}}
    )
    graph = build_graph(
        FakeKnowledgeAgent(),
        memory_saver(),
        context_extractor=extractor,
        summarizer=FakeSummarizer(),
    )

    ask_turns(graph, "c1", 0, 21)

    context = saved_context(graph, "c1")
    assert context["user_intent"] == "general_information"
    assert context["conversation_summary"] == "Summary of: Q0?, Q1?, Q2?, Q3?, Q4?"


def test_summary_is_stored_encrypted():

    saver = memory_saver()
    graph, _, _ = summary_graph(saver=saver)

    ask_turns(graph, "c1", 0, 20)

    assert saved_context(graph, "c1")["conversation_summary"].startswith("Summary of:")
    for value in saver.stored_bytes():
        assert b"Summary of" not in value


# Deadline


def ask_with_deadline(graph, conversation_id, question, seconds):

    # One question with a deadline of the given seconds, as the API sends it

    config = {
        "configurable": {"thread_id": conversation_id, "deadline": Deadline(seconds)}
    }
    result = graph.invoke(
        {"messages": [HumanMessage(content=question)]}, config=config, durability="exit"
    )

    return result


def test_context_update_is_skipped_when_the_answer_would_be_short_of_time():

    agent = FakeKnowledgeAgent()
    graph, extractor = context_graph(agent)

    result = ask_with_deadline(graph, "c1", "How do I renew my passport?", 10)

    # The question is still answered, with the context it had

    assert extractor.calls == []
    assert result["failure"] is None
    assert result.get("context") is None


def test_context_update_runs_when_there_is_time():

    graph, extractor = context_graph(FakeKnowledgeAgent())

    ask_with_deadline(graph, "c1", "How do I renew my passport?", 25)

    assert len(extractor.calls) == 1


def test_summary_is_postponed_when_short_of_time_and_made_by_a_later_turn():

    graph, _, summarizer = summary_graph(max_turns=2)
    ask_turns(graph, "c1", 1, 6)

    # Too little time on this turn: nothing is summarized and no turn is lost

    summarizer.calls.clear()
    turn_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": "c1", "deadline": Deadline(4)}}
    graph.invoke(
        {"messages": [question_message("Q7?", turn_id)]},
        config=config,
        durability="exit",
    )
    postponed = list(summarizer.calls)

    ask_turns(graph, "c1", 8, 1)

    assert postponed == []
    assert summarizer.calls[0]["questions"] == ["Q1?", "Q2?", "Q3?", "Q4?", "Q5?"]


def fixed_deadline(seconds):

    # A deadline whose clock never moves, so the time left is exact

    deadline = Deadline(seconds, clock=lambda: 0.0)

    return deadline


def ask_turn_by(graph, conversation_id, question, deadline):

    # One question with its own turn ID and the given deadline

    config = {"configurable": {"thread_id": conversation_id, "deadline": deadline}}
    result = graph.invoke(
        {"messages": [question_message(question, str(uuid.uuid4()))]},
        config=config,
        durability="exit",
    )

    return result


def test_summary_runs_with_five_seconds_left_and_gets_the_rest_minus_the_save_reserve():

    graph, _, summarizer = summary_graph(max_turns=2)
    ask_turns(graph, "c1", 0, 6)

    ask_turn_by(graph, "c1", "Q6?", fixed_deadline(5))

    assert summarizer.calls[0]["questions"] == numbered(0, 5)
    assert summarizer.calls[0]["timeout"] == 3


def test_summary_timeout_is_capped_at_its_own_limit():

    graph, _, summarizer = summary_graph(max_turns=2)
    ask_turns(graph, "c1", 0, 6)

    ask_turn_by(graph, "c1", "Q6?", fixed_deadline(25))

    assert summarizer.calls[0]["timeout"] == SUMMARY_TIMEOUT_SECONDS == 8


def test_summary_is_postponed_below_five_seconds():

    graph, _, summarizer = summary_graph(max_turns=2)
    ask_turns(graph, "c1", 0, 6)

    result = ask_turn_by(graph, "c1", "Q6?", fixed_deadline(4.9))

    # The answer stands; memory and the context are as they were

    assert result["failure"] is None
    assert summarizer.calls == []
    assert remembered_questions(graph, "c1") == numbered(0, 7)
    assert saved_context(graph, "c1").get("conversation_summary") is None


# Summary read from PostgreSQL


class FakeTurnSource:
    """Serves the saved turns like ConversationService.unsummarized_turns (or raises the given
    error), and records each call.
    """

    def __init__(self, error=None):

        self.error = error
        self.turns = []
        self.calls = []

    def unsummarized_turns(self, conversation_id, after_turn_id, limit):

        self.calls.append(
            {
                "conversation_id": conversation_id,
                "after_turn_id": after_turn_id,
                "limit": limit,
            }
        )
        if self.error is not None:
            raise self.error

        # The saved turns after the cursor, oldest first; all when it is None

        start = 0
        for index, turn in enumerate(self.turns):
            if turn_id_of(turn) == after_turn_id:
                start = index + 1

        batch = self.turns[start : start + limit]

        return batch


def saved_turn(question, turn_id):

    # A turn as the store gives it back: the question named after its turn, and the answer

    turn = [
        question_message(question, turn_id),
        AIMessage(content=f"Answer to: {question}"),
    ]

    return turn


def source_graph(source, summarizer=None):

    # A remembering graph whose summary reads its turns from the source

    summarizer = summarizer if summarizer is not None else FakeSummarizer()
    graph = build_graph(
        FakeKnowledgeAgent(),
        memory_saver(),
        2,
        summarizer=summarizer,
        turn_source=source,
    )

    return graph, summarizer


def ask_saved_turns(graph, source, conversation_id, first, count):

    # Questions numbered from first; each is saved to the source after its run, as complete() does

    turn_ids = []
    config = {"configurable": {"thread_id": conversation_id}}
    for number in range(first, first + count):
        turn_id = str(uuid.uuid4())
        graph.invoke(
            {"messages": [question_message(f"Q{number}?", turn_id)]},
            config=config,
            durability="exit",
        )
        source.turns.append(saved_turn(f"Q{number}?", turn_id))
        turn_ids.append(turn_id)

    return turn_ids


def test_summary_reads_its_batch_from_the_turn_source():

    source = FakeTurnSource()
    graph, summarizer = source_graph(source)

    turn_ids = ask_saved_turns(graph, source, "c1", 0, 12)

    # The first batch starts at the beginning; the next one after the turn the summary covers

    assert source.calls == [
        {"conversation_id": "c1", "after_turn_id": None, "limit": SUMMARY_BATCH_TURNS},
        {
            "conversation_id": "c1",
            "after_turn_id": turn_ids[4],
            "limit": SUMMARY_BATCH_TURNS,
        },
    ]
    assert summarizer.calls[1]["questions"] == numbered(5, 10)
    assert saved_context(graph, "c1")["summarized_through_turn_id"] == turn_ids[9]
    assert remembered_questions(graph, "c1") == numbered(10, 12)


def test_summary_of_trimmed_turns_removes_nothing_from_memory():

    # Five older turns PostgreSQL has, but memory no longer holds

    source = FakeTurnSource()
    for number in range(5):
        source.turns.append(saved_turn(f"Old{number}?", str(uuid.uuid4())))
    oldest_id = turn_id_of(source.turns[-1])
    graph, summarizer = source_graph(source)

    ask_saved_turns(graph, source, "c1", 0, 7)

    context = saved_context(graph, "c1")
    assert summarizer.calls[0]["questions"] == [
        "Old0?",
        "Old1?",
        "Old2?",
        "Old3?",
        "Old4?",
    ]
    assert context["summarized_through_turn_id"] == oldest_id
    assert remembered_questions(graph, "c1") == numbered(0, 7)


def test_turn_source_failure_postpones_the_summary():

    source = FakeTurnSource(error=MemoryUnavailableError("down"))
    graph, summarizer = source_graph(source)

    ask_saved_turns(graph, source, "c1", 0, 6)
    result = ask_turn_by(graph, "c1", "Q6?", fixed_deadline(25))

    # The answer stands; the summary waits and no turn leaves memory

    assert result["failure"] is None
    assert len(source.calls) == 1
    assert summarizer.calls == []
    assert saved_context(graph, "c1").get("conversation_summary") is None
    assert remembered_questions(graph, "c1") == numbered(0, 7)


def test_batch_reaching_into_the_window_is_not_summarized():

    source = FakeTurnSource()
    graph, summarizer = source_graph(source)
    ask_saved_turns(graph, source, "c1", 0, 6)

    # The store's oldest unsummarized turns now reach Q5, which the model still sees

    del source.turns[0]
    ask_saved_turns(graph, source, "c1", 6, 1)

    assert source.calls[0]["after_turn_id"] is None
    assert summarizer.calls == []
    assert saved_context(graph, "c1").get("conversation_summary") is None
    assert remembered_questions(graph, "c1") == numbered(0, 7)


def test_the_knowledge_agent_gets_the_runs_deadline():

    agent = FakeKnowledgeAgent()
    graph = build_graph(agent)
    deadline = Deadline(20)

    graph.invoke(
        {"messages": [HumanMessage(content="Synthetic question?")]},
        config={"configurable": {"deadline": deadline}},
    )

    assert agent.calls[0]["deadline"] is deadline


def test_question_the_search_refuses_gets_advice_not_unavailable():

    agent = FakeKnowledgeAgent(error=KnowledgeServiceRequestError("rejected"))

    result = ask(build_graph(agent), "Synthetic question?")

    assert result["failure"] == FAILURE_INVALID_QUESTION
    assert result["reply"].content == INVALID_QUESTION_REPLY


# Intent


class FakeIntentRouter:
    """Returns the scripted decision for each message (a service request by default; an exception
    is raised), and records each call.
    """

    def __init__(self, decisions):

        self.decisions = decisions
        self.calls = []

    def decide(
        self,
        question,
        context=None,
        previous_question=None,
        previous_reply=None,
        timeout=None,
    ):

        self.calls.append(
            {
                "question": question,
                "context": context,
                "previous_question": previous_question,
                "previous_reply": previous_reply,
                "timeout": timeout,
            }
        )
        decision = self.decisions.get(question, {"intent": INTENT_SERVICE_REQUEST})
        if isinstance(decision, Exception):
            raise decision

        return IntentDecision(**decision)


GREETING_REPLY = "Hello! How can I help you with government services today?"
THANKS_REPLY = "You're welcome! Let me know if you need anything else."
CLARIFY_REPLY = "Which service do you need help with?"

INTENT_DECISIONS = {
    "Hello!": {"intent": INTENT_CHAT, "reply": GREETING_REPLY},
    "Thanks!": {"intent": INTENT_CHAT, "reply": THANKS_REPLY},
    "I need help": {"intent": INTENT_CLARIFY, "reply": CLARIFY_REPLY},
}


def intent_graph(
    agent, decisions=INTENT_DECISIONS, saver=None, max_turns=DEFAULT_MAX_TURNS
):

    # A remembering graph with the intent and context nodes

    router = FakeIntentRouter(decisions)
    extractor = FakeContextExtractor(PASSPORT_UPDATES)
    graph = build_graph(
        agent,
        saver if saver is not None else memory_saver(),
        max_turns,
        context_extractor=extractor,
        intent_router=router,
    )

    return graph, router, extractor


def test_intent_node_is_added_only_with_a_router():

    assert (
        INTENT_NODE
        not in build_graph(FakeKnowledgeAgent(), memory_saver()).get_graph().nodes
    )
    assert INTENT_NODE in intent_graph(FakeKnowledgeAgent())[0].get_graph().nodes
    assert (
        INTENT_NODE
        in build_graph(FakeKnowledgeAgent(), intent_router=FakeIntentRouter({}))
        .get_graph()
        .nodes
    )


def test_chat_is_answered_without_context_search_or_answer_call():

    agent = FakeKnowledgeAgent()
    graph, router, extractor = intent_graph(agent)

    result = ask_in(graph, "c1", "Hello!")

    assert result["reply"].content == GREETING_REPLY
    assert result["intent"] == INTENT_CHAT
    assert result["failure"] is None
    assert result["knowledge_answer"] is None
    assert len(router.calls) == 1
    assert extractor.calls == []
    assert agent.calls == []


def test_clarify_asks_its_question_without_context_search_or_answer_call():

    agent = FakeKnowledgeAgent()
    graph, _, extractor = intent_graph(agent)

    result = ask_in(graph, "c1", "I need help")

    assert result["reply"].content == CLARIFY_REPLY
    assert result["intent"] == INTENT_CLARIFY
    assert extractor.calls == []
    assert agent.calls == []


def test_service_request_runs_the_existing_workflow():

    agent = FakeKnowledgeAgent()
    graph, _, extractor = intent_graph(agent)

    result = ask_in(graph, "c1", "How do I renew my passport?")

    assert result["intent"] == INTENT_SERVICE_REQUEST
    assert result["reply"].content == "Answer to: How do I renew my passport?"
    assert len(extractor.calls) == 1
    assert len(agent.calls) == 1


def test_chat_turn_is_remembered_and_the_context_is_kept():

    agent = FakeKnowledgeAgent()
    graph, _, _ = intent_graph(agent)

    ask_in(graph, "c1", "How do I renew my passport?")
    ask_in(graph, "c1", "Thanks!")
    ask_in(graph, "c1", "What does it cost for a child?")

    assert remembered(graph, "c1")[2:4] == ["Thanks!", THANKS_REPLY]
    assert agent.calls[1]["context"].active_service == "passport renewal"
    assert [message.content for message in agent.calls[1]["history"]][2:] == [
        "Thanks!",
        THANKS_REPLY,
    ]


def test_answer_to_a_clarifying_question_reaches_the_workflow_with_the_clarification():

    agent = FakeKnowledgeAgent()
    graph, router, _ = intent_graph(agent)

    ask_in(graph, "c1", "I need help")
    ask_in(graph, "c1", "How do I renew my passport?")

    assert router.calls[1]["previous_question"] == "I need help"
    assert router.calls[1]["previous_reply"] == CLARIFY_REPLY
    assert [message.content for message in agent.calls[0]["history"]] == [
        "I need help",
        CLARIFY_REPLY,
    ]


def test_router_gets_the_conversation_context():

    graph, router, _ = intent_graph(FakeKnowledgeAgent())

    ask_in(graph, "c1", "How do I renew my passport?")
    ask_in(graph, "c1", "Thanks!")

    assert router.calls[0]["context"] is None
    assert router.calls[1]["context"]["active_service"] == "passport renewal"


@pytest.mark.parametrize(
    "error",
    [LLMTimeoutError("The LLM provider did not respond in time"), IntentError("invalid")],
)
def test_failed_intent_call_falls_back_to_the_workflow(error):

    agent = FakeKnowledgeAgent()
    graph, _, _ = intent_graph(agent, decisions={"Hello!": error})

    result = ask_in(graph, "c1", "Hello!")

    assert result["intent"] == INTENT_SERVICE_REQUEST
    assert result["reply"].content == "Answer to: Hello!"
    assert result["failure"] is None
    assert len(agent.calls) == 1


def test_intent_is_skipped_when_short_of_time():

    agent = FakeKnowledgeAgent()
    graph, router, _ = intent_graph(agent)

    result = ask_with_deadline(graph, "c1", "Hello!", 10)

    assert router.calls == []
    assert result["reply"].content == "Answer to: Hello!"


def test_intent_call_gets_its_own_timeout_when_there_is_time():

    graph, router, _ = intent_graph(FakeKnowledgeAgent())

    ask_with_deadline(graph, "c1", "Hello!", 25)

    assert router.calls[0]["timeout"] == INTENT_TIMEOUT_SECONDS


def test_empty_message_makes_no_intent_call_and_gets_advice():

    # The fake agent raises like the real one, which checks the question first

    graph, router, _ = intent_graph(
        FakeKnowledgeAgent(error=InvalidQuestionError(EMPTY_QUESTION_REPLY))
    )

    result = ask_in(graph, "c1", "   ")

    assert router.calls == []
    assert result["reply"].content == EMPTY_QUESTION_REPLY
    assert result["failure"] == FAILURE_INVALID_QUESTION


def test_chat_without_memory_is_answered_by_the_intent_node():

    agent = FakeKnowledgeAgent()
    graph = build_graph(agent, intent_router=FakeIntentRouter(INTENT_DECISIONS))

    result = ask(graph, "Hello!")

    assert result["reply"].content == GREETING_REPLY
    assert agent.calls == []


def test_chat_turns_are_trimmed_like_any_turn():

    graph, _, _ = intent_graph(FakeKnowledgeAgent(), max_turns=2)

    ask_in(graph, "c1", "How do I renew my passport?")
    ask_in(graph, "c1", "Thanks!")
    ask_in(graph, "c1", "Hello!")

    assert remembered(graph, "c1") == [
        "Thanks!",
        THANKS_REPLY,
        "Hello!",
        GREETING_REPLY,
    ]


def test_chat_reply_is_stored_encrypted():

    saver = memory_saver()
    graph, _, _ = intent_graph(FakeKnowledgeAgent(), saver=saver)

    ask_in(graph, "c1", "Hello!")

    stored = saver.stored_bytes()
    assert stored
    for value in stored:
        assert b"government services today" not in value


# Routing


class FakeRouter:
    """Routes like Router.route, giving the listed routes in turn, and records each call."""

    def __init__(self, *routes):

        self.routes = ROUTE_DESCRIPTIONS
        self.answers = list(routes)
        self.calls = []

    def route(self, question, request_id=None, history=()):

        self.calls.append(
            {"question": question, "request_id": request_id, "history": list(history)}
        )

        # The next route, or the last one again

        chosen = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]

        return chosen


class FakeSmallTalk:
    """Answers like SmallTalkResponder.answer, or raises the given error, and records each call."""

    def __init__(self, error=None):

        self.error = error
        self.calls = []

    def answer(self, question, request_id=None, history=()):

        self.calls.append(question)
        if self.error is not None:
            raise self.error

        answer = SmallTalkAnswer(
            answer=f"Small talk to: {question}", prompt_version="v1"
        )

        return answer


def routed_graph(route, agent=None, small_talk=None, checkpointer=None):

    # A graph with a router that always or in turn chooses the given routes

    routes = route if isinstance(route, list) else [route]
    graph = build_graph(
        agent or FakeKnowledgeAgent(),
        checkpointer,
        router=FakeRouter(*routes),
        small_talk=small_talk or FakeSmallTalk(),
    )

    return graph


def test_every_message_is_validated_first():

    nodes = routed_graph(ROUTE_KNOWLEDGE).get_graph().nodes

    assert INPUT_VALIDATION_NODE in nodes
    assert ROUTER_NODE in nodes


def test_invalid_message_reaches_neither_the_router_nor_an_agent():

    agent = FakeKnowledgeAgent()
    router = FakeRouter(ROUTE_KNOWLEDGE)
    graph = build_graph(agent, router=router, small_talk=FakeSmallTalk())

    result = ask(graph, "x" * 1001)

    assert result["reply"].content == LONG_QUESTION_REPLY
    assert result["failure"] == FAILURE_INVALID_QUESTION
    assert router.calls == []
    assert agent.calls == []


def test_knowledge_route_goes_to_the_knowledge_agent():

    small_talk = FakeSmallTalk()

    result = ask(
        routed_graph(ROUTE_KNOWLEDGE, small_talk=small_talk), "Synthetic question?"
    )

    assert result["reply"].content == "Answer to: Synthetic question?"
    assert result["route"] == ROUTE_KNOWLEDGE
    assert result["knowledge_answer"]["answer"] == "Answer to: Synthetic question?"
    assert small_talk.calls == []


def test_small_talk_route_goes_to_the_small_talk_responder():

    agent = FakeKnowledgeAgent()

    result = ask(routed_graph(ROUTE_SMALL_TALK, agent=agent), "Hello!")

    assert result["reply"].content == "Small talk to: Hello!"
    assert result["route"] == ROUTE_SMALL_TALK
    assert result["knowledge_answer"] is None
    assert result["failure"] is None
    assert agent.calls == []


def test_router_gets_the_question_history_and_request_id():

    router = FakeRouter(ROUTE_KNOWLEDGE)
    graph = build_graph(FakeKnowledgeAgent(), router=router, small_talk=FakeSmallTalk())

    graph.invoke(
        {
            "messages": [
                HumanMessage(content="First?"),
                AIMessage(content="One."),
                HumanMessage(content="Online"),
            ]
        },
        config={"metadata": {"request_id": "abc123"}},
    )

    assert router.calls[0]["question"] == "Online"
    assert [message.content for message in router.calls[0]["history"]] == [
        "First?",
        "One.",
    ]
    assert router.calls[0]["request_id"] == "abc123"


def test_small_talk_failure_gives_a_safe_reply():

    small_talk = FakeSmallTalk(
        error=LLMTimeoutError("The LLM provider did not respond in time")
    )

    result = ask(routed_graph(ROUTE_SMALL_TALK, small_talk=small_talk), "Hello!")

    assert result["reply"].content == ASSISTANT_UNAVAILABLE_REPLY
    assert result["failure"] == FAILURE_UNAVAILABLE


def test_router_with_a_route_that_has_no_agent_stops_the_build():

    with pytest.raises(ValueError):
        build_graph(FakeKnowledgeAgent(), router=FakeRouter(ROUTE_KNOWLEDGE))


def test_small_talk_turn_is_remembered_and_the_last_answer_is_cleared():

    graph = routed_graph(
        [ROUTE_KNOWLEDGE, ROUTE_SMALL_TALK], checkpointer=memory_saver()
    )

    ask_in(graph, "c1", "Synthetic question?")
    result = ask_in(graph, "c1", "Thanks!")

    # The earlier knowledge answer is not reported as this turn's answer

    assert result["knowledge_answer"] is None
    assert remembered(graph, "c1") == [
        "Synthetic question?",
        "Answer to: Synthetic question?",
        "Thanks!",
        "Small talk to: Thanks!",
    ]
