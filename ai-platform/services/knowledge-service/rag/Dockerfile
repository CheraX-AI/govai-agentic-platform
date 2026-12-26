# Build from ai-platform/ so the shared privacy module is included.
# GovAI knowledge service (RAG): internal retrieval API for agent-service.
#
# Settings (Cloudflare Workers AI embeddings, ChromaDB, SeaweedFS) come from the environment at runtime,
# never from the image. See ai-platform/docker-compose.ai.yml.

FROM python:3.13-slim

# No .pyc files, unbuffered logs, no pip cache in the image
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv/govai/services/knowledge-service/rag

# Install the dependencies first, so this layer is reused when only the code changes
COPY shared/pyproject.toml shared/govai_privacy.py \
    shared/govai_observability.py /srv/govai/shared/
COPY services/knowledge-service/rag/requirements.txt .
RUN pip install -r requirements.txt

# Copy the service code
COPY services/knowledge-service/rag/app ./app
COPY services/knowledge-service/rag/scripts ./scripts
COPY services/knowledge-service/rag/dashboard.py ./dashboard.py

# Run as a non-root user
RUN useradd --create-home --uid 10001 govai \
    && chown -R govai:govai /srv/govai
USER govai

# Listen on every container interface; compose does not publish this port, so only
# containers on the GovAI network (the agent service) can reach the API
EXPOSE 8020
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8020"]
