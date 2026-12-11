GovAI Member 2 - mock department MCP tools, first milestone

This is a local development service using official MCP Python SDK 2.3.0.
No department backend is required. It uses no citizen accounts or private data.
The synthetic TIN form is a proposed team contract, not an official IRD form.

Files:
  mock_department.json: synthetic form and document requirements
  department.py: typed adapter boundary, validation and mock implementation
  fixtures/demo_tin_registration_v1.pdf: blank, clearly labelled synthetic form
  server.py: four MCP tools, strict arguments, explicit mock-only stdio entrypoint
  test_server.py: real MCP client discovery, tool calls and boundary checks
  smoke_test.py: four-tool and PDF-resource smoke test using in-memory MCP

From this directory in PowerShell:
  .\.venv\Scripts\python.exe -m pytest -q
  .\.venv\Scripts\python.exe smoke_test.py

get_form_document returns metadata and an MCP resource_link. Its fixed
govai-mock resource is read via MCP read_resource, not an arbitrary HTTP URL.
The template is a blank demonstration PDF, not an official form or a generated
citizen draft. It has no personal records or interactive PDF fields. A 64 KiB
limit, PDF header/trailer and pinned SHA-256 detect missing, invalid, oversize
or mismatched document files. The hash is in mock_department.json.

For a separate local stdio MCP host (terminal alone waits for protocol input):
  $env:GOVAI_MCP_MODE = 'mock'
  .\.venv\Scripts\python.exe server.py
  Remove-Item Env:\GOVAI_MCP_MODE

No HTTP listener is started. This milestone is not an authenticated deployed
service and must not be exposed through a public bridge. Citizen-data, drafts,
official submission and extraction are not implemented or advertised as tools.

The input schema permits the one agreed example form ID. Unknown fields and
identity-selection/URL arguments fail before the department adapter executes.
Structured results identify themselves as synthetic mock data. Missing/production
mode fails rather than falling back to fixtures. This project has no live adapter
or secrets yet; Member 4's eventual HTTP adapter belongs behind the same boundary.

Backend failures use safe structured errors and a bounded tool timeout. This
development timeout will need alignment with the agreed agent request budget.

Remaining: HTTP adapter and final department document contract, trusted identity/consent delegation,
owner-scoped core tools, draft validation, deployment configuration and CI.
