"""Reads the single JSON object an agent asked the model to return."""

import json


# Errors

class ModelReplyError(Exception):
    """The model's reply was not the JSON the prompt asked for."""


# Public functions

def read_json_object(reply):
    """The JSON object in the model's reply; ModelReplyError when there is none."""

    # Take the outermost braces, so text or code fences around the JSON are ignored
    start = reply.find("{")
    end = reply.rfind("}")
    if start == -1 or end < start:
        raise ModelReplyError("The model returned no JSON object")

    try:
        # Read the JSON text
        data = json.loads(reply[start:end + 1])

    except json.JSONDecodeError:
        raise ModelReplyError("The model returned invalid JSON") from None

    if not isinstance(data, dict):
        raise ModelReplyError("The model returned no JSON object")

    return data
