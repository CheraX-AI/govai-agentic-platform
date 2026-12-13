# Actual-service-only layout

Runtime code stays under src/govai_mcp, with strict models, one actual HTTP
adapter and the MCP stdio server. There is no mock startup or local adapter.

The tests/fixtures, tests/helpers and tests/smoke folders were removed. The
JSON/PDF samples are deleted from the current MCP tree, not moved or embedded
as encoded data. Fake account tests and MockTransport-based tests are removed.
No test-only data is packaged with the runtime.

tests/conftest.py prepares real HTTP adapters against the configured Go service.
It supplies connection setup, not fabricated responses. Required backend tests
fail if the service is absent; there are no skip-based replacements for them.
Invalid caller arguments and wrong operator configuration are normal negative
inputs. Existing runtime guards are retained even where backend fault injection
coverage is no longer available without mocks.

scripts/run_department_checks.py builds/starts the actual department source and
runs pytest plus the independent stdio client check. CI checks out the reviewed
Go commit separately and invokes this runner; other service commands are unchanged.
The runner owns its temporary build directory and child process only, and cleans
those resources after tests without touching source or existing applications.

reference/ keeps the API contract, actual PDF hash pins and coverage notes.
The pin JSON remains runtime configuration, not a sample fixture. No history
rewrite is performed: previously committed samples remain in older Git commits.
