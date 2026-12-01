package httpapi_test

import (
	"bufio"
	"context"
	"encoding/json"
	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/chat"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/httpapi"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

type progressiveAgent struct {
	release     chan struct{}
	called      int
	interrupted bool
}

func (a *progressiveAgent) Ask(context.Context, chatcontract.Question) (chatcontract.Reply, error) {
	return chatcontract.Reply{Answer: "Legacy"}, nil
}
func (a *progressiveAgent) AskStream(ctx context.Context, q chatcontract.Question, emit func(string) error) (chatcontract.Reply, error) {
	a.called++
	if q.ConversationID() != "" {
		return chatcontract.Reply{}, chat.ErrNotFound
	}
	if err := emit("Synthetic"); err != nil {
		return chatcontract.Reply{}, err
	}
	select {
	case <-a.release:
	case <-ctx.Done():
		return chatcontract.Reply{}, ctx.Err()
	}
	if a.interrupted {
		return chatcontract.Reply{}, chat.ErrUnavailable
	}
	return chatcontract.Reply{Answer: "Synthetic", ConversationID: "3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"}, nil
}
func TestAuthenticatedProgressiveRoute(t *testing.T) {
	f := newFixture(t)
	agent := &progressiveAgent{release: make(chan struct{})}
	router, err := httpapi.NewRouter(f.verifier, agent, nil, httpapi.Settings{})
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewTLSServer(router)
	defer server.Close()
	token := f.token(t, nil)
	request := func(token, body string) *http.Request {
		r, _ := http.NewRequest("POST", server.URL+"/api/chat/message", strings.NewReader(body))
		r.Header.Set("Content-Type", "application/json")
		r.Header.Set("Accept", chatcontract.StreamMedia)
		if token != "" {
			r.Header.Set("Authorization", "Bearer "+token)
		}
		return r
	}
	client := server.Client()
	client.Timeout = 2 * time.Second
	denied, err := client.Do(request("", `{"message":"Synthetic question"}`))
	if err != nil {
		t.Fatal(err)
	}
	denied.Body.Close()
	if denied.StatusCode != 401 || agent.called != 0 {
		t.Fatal("stream bypassed authentication")
	}
	response, err := client.Do(request(token, `{"message":"Synthetic question"}`))
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	reader := bufio.NewReader(response.Body)
	line, err := reader.ReadString('\n')
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(line, `"type":"text"`) {
		t.Fatal("first text was not flushed before final")
	}
	close(agent.release)
	rest, err := io.ReadAll(reader)
	if err != nil {
		t.Fatal(err)
	}
	final, err := chatcontract.ReadStream(strings.NewReader(line+string(rest)), nil)
	if err != nil || final.Answer != "Synthetic" || !chatcontract.ValidConversationID(final.ConversationID) {
		t.Fatal("invalid final", err)
	}
	body, _ := json.Marshal(map[string]string{"message": "Synthetic question", "conversation_id": final.ConversationID})
	other := f.token(t, map[string]any{"sub": "different-citizen"})
	denied, err = client.Do(request(other, string(body)))
	if err != nil {
		t.Fatal(err)
	}
	denied.Body.Close()
	if denied.StatusCode != 404 || agent.called != 2 {
		t.Fatal("stream bypassed ownership")
	}
}
