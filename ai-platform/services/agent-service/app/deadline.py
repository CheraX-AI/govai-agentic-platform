"""A chat request's time budget: how long each step may take so the reply is sent before the caller gives up."""

import math
import time
from contextlib import contextmanager

# core-service sends the milliseconds it will still wait, minus a margin for the network
BUDGET_HEADER = "X-GovAI-Budget-Ms"

# Bounds for the budget, from the header or AGENT_REQUEST_DEADLINE_SECONDS
MIN_BUDGET_SECONDS = 1
MAX_BUDGET_SECONDS = 30
DEFAULT_BUDGET_SECONDS = 25


# Deadline

class Deadline:
    """The moment the reply must be ready by, and how long each step of the request took."""

    def __init__(self, seconds, clock=time.monotonic):

        self.clock = clock
        self.started_at = clock()
        self.ends_at = self.started_at + seconds
        self.timings = {}

    def remaining(self):

        # Seconds left, never below zero
        left = max(0.0, self.ends_at - self.clock())

        return left

    def allows(self, seconds):

        allowed = self.remaining() >= seconds

        return allowed

    def timeout(self, limit, reserve=0):
        """The step's own limit, cut so reserve seconds are still left after it; 0 when no time is left."""

        seconds = max(0.0, min(limit, self.remaining() - reserve))

        return seconds

    @contextmanager
    def step(self, name):
        """Record how long a named step took, in milliseconds, even when it fails."""

        started = self.clock()
        try:
            yield
        finally:
            self.timings[name] = round((self.clock() - started) * 1000)

    def total_ms(self):

        total = round((self.clock() - self.started_at) * 1000)

        return total


# Public functions

def unlimited():
    """A deadline that never ends, for runs nobody waits on (LangGraph Studio, the Chainlit chat, tests)."""

    deadline = Deadline(math.inf)

    return deadline


def deadline_from(config):
    """The deadline a graph run was given in config["configurable"], or an unlimited one."""

    deadline = (config.get("configurable") or {}).get("deadline") or unlimited()

    return deadline


def budget_seconds(header_value, default_seconds):
    """The caller's budget from the header, never above the agent's own; the agent's own when the header is missing or invalid."""

    # Only plain digits are read, so a malformed header cannot raise
    text = (header_value or "").strip()
    if not text.isdigit():
        return default_seconds

    seconds = int(text) / 1000
    if seconds < MIN_BUDGET_SECONDS:
        return MIN_BUDGET_SECONDS

    budget = min(seconds, default_seconds)

    return budget
