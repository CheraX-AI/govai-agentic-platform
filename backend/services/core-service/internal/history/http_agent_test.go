package history

import (
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

const (
	testConversation = "3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"
	testTime         = `"2026-11-22T09:00:00Z"`
)

func agentFor(t *testing.T, handler http.HandlerFunc, timeout time.Duration) *HTTPAgent {
	t.Helper()
	server := httptest.NewTLSServer(handler)
	t.Cleanup(server.Close)
	agent, err := NewHTTP(
		HTTPConfig{URL: server.URL + "/api/v1/conversations", AuthMode: "bearer", BearerToken: "synthetic-service-secret", Timeout: timeout},
		server.Client(),
	)
	if err != nil {
		t.Fatal(err)
	}

	t.Cleanup(agent.Close)
	return agent
}

func reply(status int, body string) http.HandlerFunc {
	return func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(status)
		_, _ = io.WriteString(w, body)
	}
}

func TestHTTPAgentSendsOnlyServiceAuthAndCitizen(t *testing.T) {
	seen := map[string]string{}
	agent := agentFor(t, func(w http.ResponseWriter, r *http.Request) {
		seen[r.Method+" "+r.URL.Path+"?"+r.URL.RawQuery] = r.Header.Get("Authorization") + "|" + r.Header.Get("X-GovAI-Citizen") + "|" + r.Header.Get("X-Request-ID")
		switch {
		case r.Method == "DELETE":
			w.WriteHeader(204)
		case strings.HasSuffix(r.URL.Path, "/turns"):
			reply(200, `{"turns":[{"seq":1,"question":"Q?","answer":"A.","created_at":`+testTime+`,"answered_at":null,"blocks_version":1,"blocks":[{"type":"text","text":"A."}]}],"next_before":null}`)(w, r)
		default:
			reply(200, `{"conversations":[{"id":"`+testConversation+`","title":null,"created_at":`+testTime+`,"last_turn_at":`+testTime+`}],"next_offset":null}`)(w, r)
		}
	}, time.Second)

	ctx := WithRequestID(context.Background(), "req-1")
	page, err := agent.List(ctx, "synthetic-subject", 20, 10)
	if err != nil || len(page.Conversations) != 1 || page.Conversations[0].Title != "" {
		t.Fatalf("list: %v %+v", err, page)
	}

	turns, err := agent.Turns(ctx, "synthetic-subject", testConversation, 5, 30)
	if err != nil || len(turns.Turns) != 1 || len(turns.Turns[0].Blocks) != 1 {
		t.Fatalf("turns: %v %+v", err, turns)
	}

	if err := agent.Delete(ctx, "synthetic-subject", testConversation); err != nil {
		t.Fatalf("delete: %v", err)
	}

	want := "Bearer synthetic-service-secret|synthetic-subject|req-1"
	for _, key := range []string{
		"GET /api/v1/conversations?limit=10&offset=20",
		"GET /api/v1/conversations/" + testConversation + "/turns?before=5&limit=30",
		"DELETE /api/v1/conversations/" + testConversation + "?",
	} {
		if seen[key] != want {
			t.Fatalf("%s: got %q (all: %v)", key, seen[key], seen)
		}
	}
}

func TestHTTPAgentMapsStatuses(t *testing.T) {
	for name, tc := range map[string]struct {
		handler http.HandlerFunc
		want    error
	}{
		"not found":    {reply(404, `{"detail":"Conversation not found."}`), ErrNotFound},
		"busy":         {reply(409, `{}`), ErrUnavailable},
		"rate limited": {reply(429, `{}`), ErrUnavailable},
		"agent down":   {reply(503, `{}`), ErrUnavailable},
		"wrong token":  {reply(401, `{}`), ErrResponse},
		"extra field":  {reply(200, `{"turns":[],"owner":"x"}`), ErrResponse},
		"wrong media": {func(w http.ResponseWriter, _ *http.Request) {
			w.Header().Set("Content-Type", "text/html")
			_, _ = io.WriteString(w, `{"turns":[]}`)
		}, ErrResponse},
		"leaked turn id":   {reply(200, `{"turns":[{"seq":1,"turn_id":"x","question":"Q","answer":"A","created_at":`+testTime+`}]}`), ErrResponse},
		"invalid block":    {reply(200, `{"turns":[{"seq":1,"question":"Q","answer":"A","created_at":`+testTime+`,"blocks_version":1,"blocks":[{"type":"text","text":"<script>"}]}]}`), ErrResponse},
		"redirect ignored": {func(w http.ResponseWriter, r *http.Request) { http.Redirect(w, r, "https://elsewhere.test/", 302) }, ErrResponse},
	} {
		t.Run(name, func(t *testing.T) {
			agent := agentFor(t, tc.handler, time.Second)
			_, err := agent.Turns(context.Background(), "synthetic-subject", testConversation, 0, 20)
			if !errors.Is(err, tc.want) {
				t.Fatalf("got %v, want %v", err, tc.want)
			}
		})
	}
}

func TestHTTPAgentListNotFoundIsAWrongURL(t *testing.T) {
	agent := agentFor(t, reply(404, `{}`), time.Second)
	if _, err := agent.List(context.Background(), "synthetic-subject", 0, 20); !errors.Is(err, ErrResponse) {
		t.Fatalf("got %v", err)
	}
}

func TestHTTPAgentTimeout(t *testing.T) {
	release := make(chan struct{})

	// Keep the server silent until the client has returned. Cancellation must not
	// let the handler return an empty 200 response while timeout handling races.

	agent := agentFor(t, func(http.ResponseWriter, *http.Request) {
		<-release
	}, 50*time.Millisecond)

	// Cleanups run in reverse order: release the handler before server.Close.

	t.Cleanup(func() { close(release) })

	if _, err := agent.List(context.Background(), "synthetic-subject", 0, 20); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("got %v", err)
	}
}

func TestHTTPAgentRejectsBadInputBeforeCalling(t *testing.T) {
	called := false
	agent := agentFor(t, func(http.ResponseWriter, *http.Request) { called = true }, time.Second)
	for _, citizen := range []string{"", "has space", strings.Repeat("a", 256)} {
		if _, err := agent.List(context.Background(), citizen, 0, 20); !errors.Is(err, ErrUnavailable) {
			t.Fatalf("citizen %q: %v", citizen, err)
		}
	}

	if err := agent.Delete(context.Background(), "synthetic-subject", "../admin"); !errors.Is(err, ErrUnavailable) || called {
		t.Fatalf("bad id reached the agent: %v", err)
	}
}

func TestNewHTTPRejectsUnsafeConfig(t *testing.T) {
	client := &http.Client{}
	for name, c := range map[string]HTTPConfig{
		"http":         {URL: "http://agent.test/api/v1/conversations", AuthMode: "bearer", BearerToken: "t", Timeout: time.Second},
		"wrong path":   {URL: "https://agent.test/api/v1/chat", AuthMode: "bearer", BearerToken: "t", Timeout: time.Second},
		"no token":     {URL: "https://agent.test/api/v1/conversations", AuthMode: "bearer", Timeout: time.Second},
		"none remote":  {URL: "https://agent.test/api/v1/conversations", AuthMode: "none", Timeout: time.Second},
		"slow":         {URL: "https://agent.test/api/v1/conversations", AuthMode: "bearer", BearerToken: "t", Timeout: 9 * time.Second},
		"unknown mode": {URL: "https://agent.test/api/v1/conversations", AuthMode: "basic", BearerToken: "t", Timeout: time.Second},
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := NewHTTP(c, client); err == nil {
				t.Fatal("unsafe config accepted")
			}
		})
	}
}

func TestConversationsURL(t *testing.T) {
	for in, want := range map[string]string{
		"https://127.0.0.1:8030/api/v1/chat":    "https://127.0.0.1:8030/api/v1/conversations",
		"https://agent.test/prefix/api/v1/chat": "https://agent.test/prefix/api/v1/conversations",
		"https://agent.test/chat":               "",
		"https://agent.test/api/v1/chat?x=1":    "",
		"https://user@agent.test/api/v1/chat":   "",
	} {
		got, ok := ConversationsURL(in)
		if got != want || ok != (want != "") {
			t.Fatalf("%s: got %q", in, got)
		}
	}
}
