# GA-264 optional response streaming, version 1

## Negotiation and compatibility

Use the existing authenticated POST endpoints and request body. The exact
`Accept: application/x-ndjson` header opts in. No query parameters, caller identity,
history, prompt text or tool instructions are added. Requests without this header
keep the existing JSON response. Existing servers may answer a streaming request
with JSON; clients consume that response without issuing another request.

Paths remain web `/api/v1/web/chat` → auth gateway → core `/api/chat/message`
→ configured agent `/api/v1/chat`; mobile uses the core endpoint directly.
Cookie/session/origin/CSRF checks remain on web, bearer JWT/role/verified-email and
conversation ownership checks remain on core. The agent still requires its configured
service credential. No citizen token or cookie is forwarded to the agent.

## Frames

The response media type is `application/x-ndjson; charset=utf-8`.
Each UTF-8 JSON object occupies one newline-terminated line. Version 1 permits:

```json
{"v":1,"type":"text","text":"Provisional plain text"}
{"v":1,"type":"complete","reply":{"answer":"Provisional plain text","sources":[]}}
```

`text` carries a nonempty delta. No HTML, sources, presentation or action objects
are accepted in text frames. Clients show accumulated content as literal text with
an incomplete label. It is not a completed assistant message and has no source,
copy or action controls. It is never persisted by this change.

`complete` carries the existing reply, validated using the existing source and
optional presentation rules. If text frames were emitted, their concatenation must
equal the final answer exactly. A final-only response is allowed (e.g. a legacy
upstream or no-retrieval-result answer). Invalid presentation retains the existing
whole-extension fallback; invalid base answer/sources fail the response. Core assigns
the verified conversation ID; web and clients check continued IDs as before.
The final reply is published only after the stream closes normally. No later frame
is accepted. UI cards and citation controls are created only from that final reply.

Once output has started, failure is a terminal fixed frame:

```json
{"v":1,"type":"error"}
```

No internal exception detail is returned. EOF without a final frame, malformed
UTF-8/JSON, unsupported version/type, mismatched text and final answer, excess
content, timeout or network failure leaves partial text explicitly incomplete.
Existing errors before output begins retain HTTP status responses. No automatic
retry, resume or reconnection is performed: the existing explicit Retry warns that
the earlier question may already have been processed. New chat/logout fences stale
progress callbacks and final replies.

## Limits and flushing

- Existing request, answer (32 KiB), final reply (64 KiB) and source limits remain.
- Stream transport maximum: 256 KiB including frame overhead, 2,048 events.
- Maximum parsed line: 64 KiB plus 1 KiB framing allowance. No blank frames.
- Agent coalesces later text fragments to at least 64 UTF-8 bytes; the first
  nonempty stable fragment and final remainder may be smaller.
- Existing service/request deadlines and concurrency limits remain in place.
- Go flushes checked events immediately. Responses use `Cache-Control: no-store`
  and `X-Accel-Buffering: no`. A deployment proxy/CDN may still need its own
  buffering/compression and idle-timeout configuration verified by its owner.

Go rejects duplicate JSON object fields; final data passes the existing shared
contract before reaching clients. Client parsers independently bound byte/event
counts, split UTF-8 decoding, ordering and text/final equality. These are display
safety checks, not a claim that model text is factually grounded.

## Agent boundary and exclusions

The same LangGraph knowledge node retrieves the same documents and builds the
same existing prompt. Streaming uses custom text events and the final node update,
not graph/debug dumps or arbitrary token/tool event forwarding. The existing
document-number removal policy is preserved, including markers split across model
chunks. No prompt file, model settings or environment variable was changed.
This work does not restore missing citations, invent metadata or enable external
actions. Those remain separate integration concerns.

GA-265 adds Stop and a disconnect-aware async streaming agent path. Abort closes
supported HTTP readers, cancels async retrieval/model work and discards stale UI
results. The synchronous legacy JSON path may continue until timeout. Closing the
provider connection is not a provider-side acknowledgement that remote computation
or billing stopped; see `app/web/ga265-cancellation-status.md` for the tested scope.
No partial result is saved as a grounded final answer. Streaming is not required
for ordinary JSON chat, and adds no conversation memory/history feature.

## Implementation references

- [LangGraph custom streaming](https://reference.langchain.com/python/langgraph/config/get_stream_writer)
- [LangGraph stream modes](https://reference.langchain.com/python/langgraph/types/StreamMode)
- [Expo streaming fetch](https://docs.expo.dev/versions/latest/sdk/expo/)

The installed Expo 57 `expo/fetch` transport is used explicitly for native
streaming. No new mobile package or SDK upgrade is required.
