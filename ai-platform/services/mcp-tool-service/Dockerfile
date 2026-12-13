# Slim Python base image
FROM python:3.12-slim

# Quiet, cache-free Python and pip
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# Copy only what the service needs to run
COPY requirements.txt pyproject.toml ./
COPY src ./src
COPY reference/department-document-pins.json ./reference/department-document-pins.json

# Install the dependencies, then the package itself
RUN pip install -r requirements.txt && pip install --no-deps .

# Run as a non-root user
RUN useradd --create-home --uid 10001 govai && chown -R govai:govai /app
USER govai

# Fixed settings; base URL, allowed hosts and token come from the k3s ConfigMap and Secret
ENV GOVAI_MCP_MODE=department-http \
    GOVAI_MCP_TRANSPORT=http \
    GOVAI_MCP_HTTP_HOST=0.0.0.0 \
    GOVAI_MCP_HTTP_PORT=8040 \
    GOVAI_DEPARTMENT_PINS_FILE=/app/reference/department-document-pins.json

# Serve MCP over HTTP
EXPOSE 8040
CMD ["govai-mcp"]
