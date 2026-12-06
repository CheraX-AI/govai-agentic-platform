package httpapi_test

import (
	"context"
	"encoding/json"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/history"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/httpapi"
)

const savedConversation = "3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"

type fakeHistory struct {
	calls         int
	citizen, id   string
	offset, limit int
	before        int
	err           error
	conversations chatcontract.ConversationPage
	turns         chatcontract.TurnPage
}

func (f *fakeHistory) List(_ context.Context, citizen string, offset, limit int) (chatcontract.ConversationPage, error) {
	f.calls++
	f.citizen, f.offset, f.limit = citizen, offset, limit
	return f.conversations, f.err
}

func (f *fakeHistory) Turns(_ context.Context, citizen, id string, before, limit int) (chatcontract.TurnPage, error) {
	f.calls++
	f.citizen, f.id, f.before, f.limit = citizen, id, before, limit
	return f.turns, f.err
}

func (f *fakeHistory) Delete(_ context.Context, citizen, id string) error {
	f.calls++
	f.citizen, f.id = citizen, id
	return f.err
}

func historyRouter(t *testing.T, f *fixture, saved history.Agent) http.Handler {
	t.Helper()
	router, err := httpapi.NewRouter(
		f.verifier,
		f.agent,
		slog.New(slog.NewJSONHandler(io.Discard, nil)),
		httpapi.Settings{History: saved},
	)
	if err != nil {
		t.Fatal(err)
	}

	return router
}

func historyRequest(router http.Handler, method, target, token string) *httptest.ResponseRecorder {
	req := httptest.NewRequest(method, "https://core.test"+target, nil)
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}

	w := httptest.NewRecorder()
	router.ServeHTTP(w, req)
	return w
}

func savedTurns(t *testing.T) chatcontract.TurnPage {
	t.Helper()
	page, err := chatcontract.DecodeTurnPage([]byte(`{"turns":[{"seq":1,"question":"Q?","answer":"A.","created_at":"2026-11-22T09:00:00Z",` +
		`"blocks_version":1,"blocks":[{"type":"notice","level":"info","text":"A."}]}],"next_before":1}`))
	if err != nil {
		t.Fatal(err)
	}

	return page
}

func TestHistoryRoutesNeedACitizen(t *testing.T) {
	f := newFixture(t)
	saved := &fakeHistory{}
	router := historyRouter(t, f, saved)
	for _, tc := range []struct {
		token  string
		status int
	}{
		{"", 401},
		{"invalid", 401},
		{f.token(t, map[string]any{"email_verified": false}), 403},
		{f.token(t, map[string]any{"realm_access": map[string]any{"roles": []string{"staff"}}}), 403},
	} {
		for _, route := range []struct{ method, target string }{
			{"GET", "/api/chat/conversations"},
			{"GET", "/api/chat/conversations/" + savedConversation + "/turns"},
			{"DELETE", "/api/chat/conversations/" + savedConversation},
		} {
			if r := historyRequest(router, route.method, route.target, tc.token); r.Code != tc.status {
				t.Fatalf("%s %s: got %d, want %d", route.method, route.target, r.Code, tc.status)
			}
		}
	}

	if saved.calls != 0 {
		t.Fatal("an unauthenticated request reached the agent")
	}
}

func TestHistoryRoutesUseTheTokenSubject(t *testing.T) {
	f := newFixture(t)
	saved := &fakeHistory{turns: savedTurns(t)}
	router := historyRouter(t, f, saved)
	token := f.token(t, nil)

	r := historyRequest(router, "GET", "/api/chat/conversations?offset=40&limit=50", token)
	if r.Code != 200 || saved.citizen != "synthetic-subject" || saved.offset != 40 || saved.limit != 50 ||
		strings.TrimSpace(r.Body.String()) != `{"conversations":[]}` {
		t.Fatalf("list: %d %s", r.Code, r.Body)
	}

	r = historyRequest(router, "GET", "/api/chat/conversations/"+savedConversation+"/turns?before=7", token)
	var page map[string]any
	if r.Code != 200 || saved.id != savedConversation || saved.before != 7 || saved.limit != 20 ||
		json.Unmarshal(r.Body.Bytes(), &page) != nil || page["next_before"] != float64(1) ||
		!strings.Contains(r.Body.String(), `"blocks_version":1,"blocks":[{"type":"notice","level":"info","text":"A."}]`) {
		t.Fatalf("turns: %d %s", r.Code, r.Body)
	}

	r = historyRequest(router, "DELETE", "/api/chat/conversations/"+savedConversation, token)
	if r.Code != 204 || r.Body.Len() != 0 || saved.id != savedConversation {
		t.Fatalf("delete: %d %s", r.Code, r.Body)
	}
}

func TestHistoryRoutesValidateInput(t *testing.T) {
	f := newFixture(t)
	saved := &fakeHistory{}
	router := historyRouter(t, f, saved)
	token := f.token(t, nil)
	for _, target := range []string{
		"/api/chat/conversations?limit=51",
		"/api/chat/conversations?limit=0",
		"/api/chat/conversations?offset=10001",
		"/api/chat/conversations?offset=-1",
		"/api/chat/conversations?offset=01",
		"/api/chat/conversations?limit=1&limit=2",
		"/api/chat/conversations?owner=someone",
		"/api/chat/conversations/NOT-A-UUID/turns",
		"/api/chat/conversations/" + strings.ToUpper(savedConversation) + "/turns",
		"/api/chat/conversations/" + savedConversation + "/turns?before=0",
		"/api/chat/conversations/" + savedConversation + "/turns?offset=1",
	} {
		if r := historyRequest(router, "GET", target, token); r.Code != 400 {
			t.Fatalf("%s: got %d", target, r.Code)
		}
	}

	if saved.calls != 0 {
		t.Fatal("invalid input reached the agent")
	}
}

func TestHistoryErrorsAreMapped(t *testing.T) {
	f := newFixture(t)
	for _, tc := range []struct {
		err    error
		status int
		code   string
	}{
		{history.ErrNotFound, 404, "conversation_not_found"},
		{history.ErrUnavailable, 503, "history_unavailable"},
		{context.DeadlineExceeded, 504, "history_timeout"},
		{history.ErrResponse, 502, "invalid_agent_response"},
	} {
		router := historyRouter(t, f, &fakeHistory{err: tc.err})
		r := historyRequest(router, "GET", "/api/chat/conversations/"+savedConversation+"/turns", f.token(t, nil))
		var body map[string]string
		if r.Code != tc.status || json.Unmarshal(r.Body.Bytes(), &body) != nil || body["code"] != tc.code || body["error"] == "" {
			t.Fatalf("%v: got %d %s", tc.err, r.Code, r.Body)
		}
	}
}

func TestHistoryRejectsAnUncheckedPage(t *testing.T) {
	f := newFixture(t)
	turns := savedTurns(t)
	turns.Turns[0].Seq = 0
	router := historyRouter(t, f, &fakeHistory{turns: turns})
	if r := historyRequest(router, "GET", "/api/chat/conversations/"+savedConversation+"/turns", f.token(t, nil)); r.Code != 502 {
		t.Fatalf("got %d", r.Code)
	}
}

func TestHistoryRoutesOffWithoutAnAgent(t *testing.T) {
	f := newFixture(t)
	r := historyRequest(f.router, "GET", "/api/chat/conversations", f.token(t, nil))
	if r.Code != 404 {
		t.Fatalf("got %d", r.Code)
	}
}

func TestChatReplyBlocksPassThroughCore(t *testing.T) {
	f := newFixture(t)
	reply, err := chatcontract.DecodeReply([]byte(`{"answer":"Bring your ID.","blocks_version":1,"blocks":[` +
		`{"type":"text","text":"You need:"},{"type":"document_checklist","items":[{"text":"ID","required":true}]}]}`))
	if err != nil {
		t.Fatal(err)
	}

	f.agent.reply = reply
	r := f.send(f.token(t, nil), `{"message":"What do I bring?"}`)
	if r.Code != 200 || !strings.Contains(r.Body.String(), `"blocks_version":1,"blocks":[{"type":"text","text":"You need:"},{"type":"document_checklist","items":[{"text":"ID","required":true}]}]`) {
		t.Fatalf("blocks lost: %d %s", r.Code, r.Body)
	}

}
