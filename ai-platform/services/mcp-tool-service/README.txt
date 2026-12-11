GovAI Member 2 MCP department tools - development increment

Four read-only tools: list_department_services, get_application_form,
get_required_documents and get_form_document.

The local adapter reads synthetic mock_department.json and a blank synthetic
PDF. The PDF is exposed as an MCP resource with SHA-256/size metadata. It is
not an official IRD form. No citizen tools, draft writes or submission.

http_department.py adds an HTTP client for the proposed HTTP_CONTRACT.txt.
mock_http_department.py supplies in-memory responses with httpx2.MockTransport.
No listening port, external request or Member 4 backend is required for tests.
The client requires an explicit transport, bounds response sizes/deadlines and
refuses redirects. Results show data_source=department_http and synthetic=true.

Member 4 must still confirm this proposed contract. Live authentication, TLS
trust, runtime selection and agent integration remain later work. CLI startup
still selects local fixtures only; it does not activate the HTTP adapter.

Laptop PowerShell, from the service folder (Python 3.12 virtual environment):
  .\.venv\Scripts\python.exe -m pip install -r requirements.txt
  .\.venv\Scripts\python.exe -m pip check
  $testTemp = Join-Path $PWD ('.venv\pytest-temp-' + [guid]::NewGuid().ToString('N'))
  .\.venv\Scripts\python.exe -m pytest -q --basetemp "$testTemp" test_server.py test_http_department.py test_synthetic_profile.py
  .\.venv\Scripts\python.exe smoke_test.py
  .\.venv\Scripts\python.exe http_smoke_test.py
  .\.venv\Scripts\python.exe profile_smoke_test.py

Start local mock MCP over stdio only:
  $env:GOVAI_MCP_MODE = 'mock'
  .\.venv\Scripts\python.exe server.py

The server waits for an MCP client; use Ctrl+C to stop. Do not type ordinary
chat into its stdio channel. Smoke scripts provide automated MCP clients.
Python CI runs three test files and three smoke scripts without external APIs.
Keep .venv, credentials, caches and citizen documents outside Git. Keep *.pdf
binary in .gitattributes to preserve PDF byte integrity.

Synthetic private-access harness: see PRIVATE_ACCESS.txt. This tests fabricated
identity/consent, two-account isolation and field projection. Document/draft
adapters report unavailable. No private tools are registered and no real profile
access or token verifier is implemented.
