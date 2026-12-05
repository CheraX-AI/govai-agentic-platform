# Build from ai-platform/ so the shared privacy module is included.
# GovAI agent service: the Knowledge Agent graph, with the Chainlit chat UI.
#
# The default command starts the Chainlit chat; the agent-studio compose service
# runs the same image with `langgraph dev` for LangGraph Studio, and agent-api
# runs it with uvicorn for the internal chat API that core-service calls.
# Settings (Azure OpenAI, knowledge service, LangSmith) come from the environment at
# runtime, never from the image. See ai-platform/docker-compose.ai.yml.

FROM python:3.13-slim

# No .pyc files, unbuffered logs, no pip cache in the image
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv/govai/services/agent-service

# Install the dependencies first, so this layer is reused when only the code changes
COPY shared/pyproject.toml shared/govai_privacy.py \
    shared/govai_observability.py /srv/govai/shared/
COPY services/agent-service/requirements.txt .
RUN pip install -r requirements.txt

# Copy the service code and the LangGraph config
COPY services/agent-service/langgraph.json ./
COPY services/agent-service/app ./app
COPY services/agent-service/scripts ./scripts

# Run as a non-root user that owns the service's local runtime directories.
RUN useradd --create-home --uid 10001 govai \
    && chown -R govai:govai /srv/govai
USER govai

# Chainlit chat (8502); LangGraph dev server (2024) for agent-studio; chat API (8030) for agent-api
EXPOSE 8502 2024 8030
CMD ["chainlit", "run", "scripts/chat_ui.py", "--host", "0.0.0.0", "--port", "8502", "--headless"]
