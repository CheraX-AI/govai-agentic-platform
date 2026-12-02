# Shared chat contract helpers

`chat/` contains framework-independent TypeScript used by both clients. Client
service modules re-export these helpers so existing imports remain stable.
Keep React, React Native, authentication and application configuration in their
existing client folders. Invalid responses still follow the existing fallback.

`../testing/compileFixture.cjs` is test-only. It compiles trusted repository TS
files through Node modules with explicit dependency stubs. It rejects external
paths and never consumes RAG answers, request data or arbitrary source strings.
