"""The core-service citizen ticket, held in an object so it is never copied into logs, traces or checkpoint metadata."""


# Models

# Not a str: LangGraph copies str values of the run config into checkpoint and trace metadata
class CitizenTicket:
    """Holds the ticket value; its text form never shows it."""

    __slots__ = ("value",)

    def __init__(self, value):

        self.value = value

    def __repr__(self):

        return "CitizenTicket(<hidden>)"

    def __str__(self):

        return "CitizenTicket(<hidden>)"

    def __bool__(self):

        return bool(self.value)
