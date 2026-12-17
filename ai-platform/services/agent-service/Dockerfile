# Build from ai-platform/ so the shared privacy module is included.
# GovAI agent service: the Knowledge Agent graph, with the Chainlit chat UI.
#
# The default command starts the Chainlit chat; the agent-studio compose service
# runs the same image with `langgraph dev` for LangGraph Studio, and agent-api
# runs it with uvicorn for the internal chat API that core-service calls.
# Settings (Azure OpenAI, knowledge service, LangSmith) come from the environment at
# runtime, never from the image. See ai-platform/docker-compose.ai.yml.

# Optional offline OCR evaluation image. The default application stage below installs
# only English Tesseract, for the extraction API; it does not change the chat provider.

FROM python:3.13-slim AS extraction-base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/checks:/checks/tests \
    GOVAI_EXTRACTION_REQUIRED=1 OMP_THREAD_LIMIT=2
WORKDIR /checks
RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
       tesseract-ocr tesseract-ocr-eng tesseract-ocr-tam fonts-noto-core poppler-utils libgl1 \
    && rm -rf /var/lib/apt/lists/*
COPY services/agent-service/requirements-extraction.lock ./

# Verify every resolved package, including indirect dependencies, before install.

RUN python -m pip install --no-cache-dir --only-binary=:all: --require-hashes \
    -r requirements-extraction.lock \
    && python -m pip check
RUN useradd --create-home --uid 10001 extraction

FROM extraction-base AS extraction-check
COPY services/agent-service/app/extraction ./app/extraction
COPY services/agent-service/tests/extraction_fixtures.py \
    services/agent-service/tests/test_extraction.py \
    services/agent-service/tests/test_extraction_tools.py \
    services/agent-service/tests/test_extraction_paddle.py \
    services/agent-service/tests/test_extraction_review.py ./tests/
COPY services/agent-service/tests/test_extraction_card.py ./tests/
COPY services/agent-service/scripts/evaluate_extraction.py ./scripts/
USER extraction
CMD ["python", "-m", "pytest", "tests", "-q", "--tb=short", "-p", "no:cacheprovider"]

# Local browser review only. Publish its port on host loopback, never publicly.

FROM extraction-check AS extraction-review
EXPOSE 8095
CMD ["uvicorn", "app.extraction.review:app", "--host", "0.0.0.0", "--port", "8095", \
     "--no-access-log", "--log-level", "critical", "--limit-concurrency", "8"]

# Optional PaddleOCR comparison image. Models are downloaded at build time;
# inference receives only explicit local model paths and needs no provider key.

FROM extraction-base AS paddle-dependencies
RUN apt-get update && apt-get install --yes --no-install-recommends libgl1 \
    && rm -rf /var/lib/apt/lists/*
COPY services/agent-service/requirements-paddle.lock ./
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install --only-binary=:all: --require-hashes -r requirements-paddle.lock \
    && python -m pip check
COPY services/agent-service/scripts/prepare_paddle_models.py ./scripts/
RUN python scripts/prepare_paddle_models.py
ENV OPENBLAS_NUM_THREADS=2 MKL_NUM_THREADS=2 \
    GOVAI_PADDLE_REQUIRED=1 \
    PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True HF_HUB_OFFLINE=1 \
    PADDLE_PDX_CACHE_HOME=/tmp/govai-paddle-cache
USER extraction

# Copy changing source after the heavy dependencies to keep rebuilds small.

FROM paddle-dependencies AS paddle-review
COPY --from=extraction-check /checks/app ./app
COPY --from=extraction-check /checks/tests ./tests
COPY --from=extraction-check /checks/scripts/evaluate_extraction.py ./scripts/
EXPOSE 8095
CMD ["uvicorn", "app.extraction.review:app", "--host", "0.0.0.0", "--port", "8095", \
     "--no-access-log", "--log-level", "critical", "--limit-concurrency", "8"]

FROM python:3.13-slim

# No .pyc files, unbuffered logs, no pip cache in the image
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv/govai/services/agent-service

# Local English OCR for document extraction; two OCR threads per process
RUN apt-get update \
    && apt-get install --yes --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
ENV OMP_THREAD_LIMIT=2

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
