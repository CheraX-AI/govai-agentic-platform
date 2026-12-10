"""The conversation state the Orchestrator and every agent share."""

from langchain_core.messages import AIMessage
from langgraph.graph import MessagesState


# Models

class AgentState(MessagesState):
    """Conversation state shared by every node; messages holds the chat."""

    # The message sent back to the citizen; a message, not a str, so memory stores it encrypted
    reply: AIMessage | None

    # The agent the router chose for this turn, e.g. "knowledge"; None before routing
    route: str | None

    # The last answer with its scope and prompt version; None when the Knowledge Agent made no answer
    knowledge_answer: dict | None

    # Why there is no answer: FAILURE_INVALID_QUESTION, FAILURE_UNAVAILABLE, or None on success
    failure: str | None
