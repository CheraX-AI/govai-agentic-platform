"""LangSmith run config that names and labels one agent's LLM call."""


# Public functions


def build_trace_config(agent_name, step, prompt_version, labels=None):
    """Run config for one LLM call; labels are fixed values such as {"service_scope":
    "govai_documents"}.

    Only fixed labels are added; the question and personal details never go into
    tags or metadata.
    """

    # Name the run after the agent and its step, e.g. knowledge_agent_answer

    config = {
        "run_name": f"{agent_name}_{step}",
        "tags": ["govai", agent_name],
        "metadata": {"agent": agent_name, "prompt_version": prompt_version},
    }

    # Each label becomes a tag and a metadata entry

    for key, value in (labels or {}).items():
        config["tags"].append(value)
        config["metadata"][key] = value

    return config
