"""The conversation state the Orchestrator and every agent share."""

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import MessagesState

# Models


class AgentState(MessagesState):
    """Conversation state shared by every node; messages holds the chat."""

    # What the conversation is about, kept between turns; a ConversationContext as a dict

    context: dict | None

    # This run's intent: chat, clarify or service_request; a fixed label, never the message

    intent: str | None

    # The question rewritten for the search; a message, not a str, so even a failed run's checkpoint
    # stores it encrypted

    clarified_query: HumanMessage | None

    # Earlier facts found for this run; cleared before saving

    retrieved_memories: list[str]

    # The message sent back to the citizen; a message, not a str, so memory stores it encrypted

    reply: AIMessage | None

    # The agent the router chose for this turn, e.g. "knowledge"; None before routing

    route: str | None

    # The last answer with its scope and prompt version; None when the Knowledge Agent made no
    # answer

    knowledge_answer: dict | None

    # Why there is no answer: FAILURE_INVALID_QUESTION, FAILURE_UNAVAILABLE, or None on success

    failure: str | None

    # The application in progress (an ApplicationFlow as a dict): IDs and pending field names, never values; kept between turns
    application: dict | None

    # This turn's choices for the citizen and the draft card (IDs, title and labels, never values); the API resets both every turn
    reply_options: list[str] | None
    draft_card: dict | None
