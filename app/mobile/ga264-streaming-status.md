# GA-264 mobile response streaming

The authenticated native chat adapter now passes progressive text callbacks through
the existing session and bearer-token boundaries. The existing installed `expo/fetch`
provides the stream; shared `publicRequest` behavior for other APIs is unchanged.
Older JSON responses are consumed without a second request.

Incomplete text uses natural wrapping and the existing language font helper. It is
kept separately from completed messages, citations and template controls. Failed
responses retain an incomplete label; Retry/Edit/New chat clear or replace the
attempt and prevent stale progress from entering another thread. Normal source
and presentation validation still applies to the completed reply.

See [shared stream contract](../../backend/pkg/chatcontract/streaming-contract.md)
and [verification and remaining integration checks](../web/ga264-streaming-status.md).

Commands: `npm.cmd run typecheck`,
`node scripts/integration/check-chat-interactions.cjs`,
`node scripts/integration/check-message-templates.cjs`,
`node scripts/integration/check-native-session.cjs`,
`npm.cmd run export:android`. The web streaming matrix also executes the native
parser and API with injected synthetic transports.

Physical Android/Expo streaming and accessibility remain to be checked. An Android
export is not an APK. Upstream model cancellation belongs to GA-265.
