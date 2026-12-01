package chat

import (
	"context"
	"encoding/json"
	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestHTTPAgentStreaming(t *testing.T) {
	for _, mode := range []string{"stream", "legacy", "interrupted", "bad final", "cancel"} {
		t.Run(mode, func(t *testing.T) {
			upstream := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Header.Get("Accept") != chatcontract.StreamMedia || r.Header.Get("Authorization") != "Bearer synthetic-token" {
					t.Error("negotiation/auth lost")
				}
				var body map[string]string
				_ = json.NewDecoder(r.Body).Decode(&body)
				if body["message"] != "Synthetic question" || r.Header.Get("Cookie") != "" {
					t.Error("boundary")
				}
				if mode == "legacy" {
					w.Header().Set("Content-Type", "application/json")
					io.WriteString(w, `{"answer":"Synthetic"}`)
					return
				}
				w.Header().Set("Content-Type", chatcontract.StreamMedia)
				io.WriteString(w, "{\"v\":1,\"type\":\"text\",\"text\":\"Synthetic\"}\n")
				w.(http.Flusher).Flush()
				if mode == "cancel" {
					<-r.Context().Done()
					return
				}
				if mode == "interrupted" {
					return
				}
				answer := "Synthetic"
				if mode == "bad final" {
					answer = "Different"
				}
				b, _ := json.Marshal(map[string]any{"v": 1, "type": "complete", "reply": map[string]any{"answer": answer}})
				w.Write(append(b, '\n'))
			}))
			defer upstream.Close()
			agent, err := NewHTTP(HTTPConfig{URL: upstream.URL + "/chat", AuthMode: "bearer", BearerToken: "synthetic-token", Timeout: time.Second}, upstream.Client())
			if err != nil {
				t.Fatal(err)
			}
			defer agent.Close()
			q, _ := chatcontract.Parse(strings.NewReader(`{"message":"Synthetic question"}`))
			ctx, cancel := context.WithCancel(WithCitizen(context.Background(), "synthetic-citizen"))
			defer cancel()
			text := ""
			reply, err := agent.AskStream(ctx, q, func(s string) error {
				text += s
				if mode == "cancel" {
					cancel()
				}
				return nil
			})
			if mode == "stream" || mode == "legacy" {
				if err != nil || reply.Answer != "Synthetic" {
					t.Fatal(err)
				}
			} else if err == nil {
				t.Fatal("invalid stream accepted")
			}
			if mode != "legacy" && text != "Synthetic" {
				t.Fatal("partial not forwarded")
			}
		})
	}
}
