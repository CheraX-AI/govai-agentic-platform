"""Core adapter error boundary; only fixed, safe codes cross it."""


class CoreError(Exception):
    """Only fixed, safe codes cross this boundary; never include request values, tickets or tokens."""

    def __init__(self, code):

        self.code = code
        super().__init__(code)
