# GovAI MCP department HTTP service

Python 3.12 MCP stdio server backed by Member 4's actual Go department API.
Only department-http startup exists. There are no mock transports, fake citizen
accounts, synthetic policy harnesses or sample JSON/PDF files in this service.

## Layout

```text
src/govai_mcp/                 Server, entry point, config.py, auth.py, transport.py
src/govai_mcp/adapters/department/  HTTP adapter, pins.py, cache.py, responses.py
Dockerfile, .dockerignore     Container image (HTTP transport on port 8040)
.env.example                  Every setting with a one-line comment
scripts/check_live_department.py
scripts/run_department_checks.py
tests/conftest.py             Real-service connection setup; not fabricated data
tests/integration/            Actual HTTP/stdio and startup validation
tests/unit/test_validation.py Invalid caller/config inputs with real adapters
reference/                   Contract, reviewed PDF pins and integration notes
pyproject.toml
requirements.txt              Runtime and test packages for local runs and CI
requirements.lock             Hash-locked runtime wheels for the Docker image
```

After changing a runtime package in requirements.txt, regenerate requirements.lock
with the command in its first line.

The reviewed PDF pins in reference/department-document-pins.json remain necessary
operator configuration. They are not sample responses. PDF bytes are obtained
from the actual Go service and are not saved or bundled in this MCP repository.

## Install (Laptop PowerShell, from this folder)

Keep the existing .venv. Install/update the package:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
.\.venv\Scripts\python.exe -m pip check
```

## Runtime startup

The department service lives in its own repo, CheraX-AI/govai-demo-department-service,
and is deployed on Heroku. Run it locally from that repo, or use its Heroku URL:

```powershell
$env:GOVAI_MCP_MODE = 'department-http'
$env:GOVAI_DEPARTMENT_BASE_URL = 'http://127.0.0.1:5004'
$env:GOVAI_DEPARTMENT_PINS_FILE = (Resolve-Path reference/department-document-pins.json).Path
.\.venv\Scripts\python.exe -m govai_mcp
```

The process waits for MCP messages, not ordinary terminal chat. An agent client
can launch the same interpreter/module/environment. Missing configuration or the
removed mock mode fails explicitly. HTTP is loopback development only; other
origins require verified HTTPS. Optional GOVAI_DEPARTMENT_CA_FILE supplies its CA.

## HTTP transport

The default transport is stdio. For HTTP (used by the container), set
GOVAI_MCP_TRANSPORT=http and a token of 32-8192 printable ASCII characters:

```powershell
$env:GOVAI_MCP_TRANSPORT = 'http'
$env:MCP_TOOL_TOKEN = 'a-long-random-token-of-at-least-32-characters'
.\.venv\Scripts\python.exe -m govai_mcp
```

- MCP is served at /mcp (stateless streamable HTTP, JSON responses) on
  GOVAI_MCP_HTTP_HOST:GOVAI_MCP_HTTP_PORT (default 127.0.0.1:8040).
- Every request except GET /healthz needs `Authorization: Bearer <MCP_TOOL_TOKEN>`.
  /healthz is liveness only and never calls the department.
- Binding a non-loopback host requires GOVAI_MCP_ALLOWED_HOSTS (host:port or host:*).
- The X-GovAI-Citizen-Ticket header is passed through as an opaque value, never
  decoded or logged; core-service is the only verifier.

Cache: GOVAI_DEPARTMENT_CACHE_SECONDS (default 30, 0 = off) caches the catalogue,
form and requirements per version. The PDF is never cached; it is downloaded and
hash-checked on every call.

Internal hosts: plain HTTP is allowed for loopback and for the host names in
GOVAI_DEPARTMENT_INTERNAL_HOSTS (cluster-internal services). Other origins need HTTPS.

Synthetic flag: GOVAI_DEPARTMENT_SYNTHETIC (default true) sets the `synthetic`
label on every result; set false once the department serves real data.

Build the image with `docker build -t govai-mcp-tool-service .`. The base URL,
allowed hosts and token come from the k3s ConfigMap and Secret, never the image.

## Tests with your already running actual Go service

```powershell
$env:GOVAI_DEPARTMENT_LIVE_URL = 'http://127.0.0.1:5004'
$testTemp = Join-Path $PWD ('.venv\pytest-temp-' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -m pytest -q --basetemp "$testTemp" tests
.\.venv\Scripts\python.exe scripts/check_live_department.py --base-url http://127.0.0.1:5004
```

The default test origin is also 127.0.0.1:5004. Backend checks FAIL, rather than
skip or invent responses, when the actual service is unavailable. Invalid tool
arguments and operator settings are negative test inputs, not mocked responses.
No real citizen records, credentials, LLM calls or draft writes are involved.

To build/start an isolated actual Go service automatically, use a checkout of
CheraX-AI/govai-demo-department-service (Go 1.26+ must be installed):

```powershell
.\.venv\Scripts\python.exe scripts/run_department_checks.py --source-dir 'PATH_TO_MEMBER4_SERVICE'
```

The runner builds Go code from that folder, chooses an available loopback port,
requires readiness, runs the full suite and separate stdio client check, and
stops only the process it created. It does not restart your existing Go service.
The source is trusted operator input, never a model argument.

## CI

The MCP job checks out CheraX-AI/govai-demo-department-service at commit
417d923bd51a46cefd20eb29ea4c2d0633d4dc6d into a separate runner directory, installs
Go from that service's go.mod, and runs run_department_checks.py. This starts a
real service for every MCP CI run; no live tests are skipped. Agent/Knowledge
matrix commands are unchanged. Coverage and JUnit reports are still uploaded.

This depends on the reviewed department commit remaining accessible. Updating
it requires review and matching document-pin updates.
The CI-only checkout contains Member 4's own service files; no department sample
JSON/PDF is copied into the MCP source tree or committed as an MCP test fixture.

## Coverage limits

The suite checks actual catalogue/form/rule responses, MCP argument schemas,
unknown forms/tools, 404/405 handling, versioned PDF bytes/hash, wrong operator
pins, configuration guards, real request deadlines and real network failure.

It does not fabricate malformed/oversize backend responses or 401/403/429/5xx/
redirect replies. The existing defensive checks remain in runtime code, but this
service revision does not produce those scenarios for deterministic testing.
See reference/test-coverage.md. The removed synthetic identity tests never proved
real identity/consent; those private APIs remain unimplemented and unverified.

Ruff uses four-space indentation, 88-character wrapping where supported, double
quotes and sorted imports. Use ruff format/check on src, scripts and tests when
available. No test-data generator or response mock is required for CI.
