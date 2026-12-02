# GA-265 mobile Stop response

The authenticated composer now replaces Send with an accessible 48dp Stop action
while a request is pending. Stop aborts the current request, ends loading and keeps
partial text marked stopped/incomplete. Retry reuses the citizen turn; a new question
can also proceed. Late callbacks from the stopped attempt are ignored. No partial
answer is persisted as a complete response.

Normal request-reset/logout cleanup remains separate and clears transient state.
The Stop action does not appear on successful/failed/idle messages or local-only
mock conversations. No new preview banner or test control was added to actual screens.

See [complete behavior and verification](../web/ga265-cancellation-status.md).
Native component simulations, type checking and Android bundling are distinct from
physical-phone/TalkBack verification, which remains pending. A closed HTTP connection
does not prove that remote NVIDIA computation or billing stopped.
