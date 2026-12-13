# Slim Python base image
FROM python:3.12-slim

# Quiet, cache-free Python and pip
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# Install locked, hash-checked wheels only, so no package setup script runs
COPY requirements.lock ./
RUN pip install --require-hashes --only-binary :all: -r requirements.lock

# Copy only what the service needs to run; it runs from source, with no build step
COPY src ./src
COPY reference/department-document-pins.json ./reference/department-document-pins.json

# Run as a non-root user
RUN useradd --create-home --uid 10001 govai && chown -R govai:govai /app
USER govai

# Fixed settings; base URL, allowed hosts and token come from the k3s ConfigMap and Secret
ENV PYTHONPATH=/app/src \
    GOVAI_MCP_MODE=department-http \
    GOVAI_MCP_TRANSPORT=http \
    GOVAI_MCP_HTTP_HOST=0.0.0.0 \
    GOVAI_MCP_HTTP_PORT=8040 \
    GOVAI_DEPARTMENT_PINS_FILE=/app/reference/department-document-pins.json

# Serve MCP over HTTP
EXPOSE 8040
CMD ["python", "-m", "govai_mcp"]
