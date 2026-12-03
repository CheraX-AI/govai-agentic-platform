"""The intent read from the citizen's newest message, and the checks on the reply the intent node may send."""

import re
from typing import Literal

from pydantic import BaseModel, field_validator, model_validator

INTENT_CHAT = "chat"
INTENT_CLARIFY = "clarify"
INTENT_SERVICE_REQUEST = "service_request"

Intent = Literal["chat", "clarify", "service_request"]

# A chat reply or a clarifying question is short; a longer one is likely an answer the documents should give
MAX_REPLY_LENGTH = 400

# A digit or a link could be a fee, date, phone number or web address that no document backs
UNGROUNDED_REPLY_PATTERN = re.compile(r"\d|https?://|www\.", re.IGNORECASE)


# Models

class IntentDecision(BaseModel):
    """The intent, and for chat or clarify the reply sent to the citizen; a service request has no reply."""

    intent: Intent
    reply: str | None = None

    @field_validator("reply", mode="before")
    @classmethod
    def clean_reply(cls, value):

        # Anything but text counts as no reply
        if not isinstance(value, str):
            return None

        reply = value.strip() or None

        return reply

    @model_validator(mode="after")
    def check_reply(self):

        # The workflow answers a service request, so a reply the model wrote anyway is dropped
        if self.intent == INTENT_SERVICE_REQUEST:
            self.reply = None
            return self

        # Chat and clarify are answered here, so the reply must be safe to show without any document behind it
        if self.reply is None:
            raise ValueError("chat and clarify need a reply")
        if len(self.reply) > MAX_REPLY_LENGTH:
            raise ValueError("reply is too long")
        if UNGROUNDED_REPLY_PATTERN.search(self.reply):
            raise ValueError("reply holds a number or a link")

        return self

    def replies_directly(self):

        # Chat and clarify are answered by the intent node; a service request goes to the workflow
        direct = self.intent != INTENT_SERVICE_REQUEST

        return direct
