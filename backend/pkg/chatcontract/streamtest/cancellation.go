// Package streamtest provides reusable transport assertions for service tests.
// Application services must not import this test-only helper.
package streamtest

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
)

type Client struct {
	Ask   func(context.Context, func(string) error) error
	Close func()
}

// CheckCancellation verifies both a silent upstream and a partially sent reply.
func CheckCancellation(t *testing.T, connect func(*testing.T, *httptest.Server) Client) {
	t.Helper()
	for _, partial := range []bool{false, true} {
		name := "before text"
		if partial {
			name = "after text"
		}
		t.Run(name, func(t *testing.T) {
			started, closed, progress := make(chan struct{}), make(chan struct{}), make(chan struct{})
			upstream := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Header.Get("Accept") != chatcontract.StreamMedia {
					t.Error("stream negotiation missing")
				}
				_, _ = io.Copy(io.Discard, r.Body)
				close(started)
				if partial {
					w.Header().Set("Content-Type", chatcontract.StreamMedia)
					_, _ = io.WriteString(w, "{\"v\":1,\"type\":\"text\",\"text\":\"Synthetic\"}\n")
					w.(http.Flusher).Flush()
				}
				select {
				case <-r.Context().Done():
					close(closed)
				case <-time.After(3 * time.Second):
				}
			}))
			defer upstream.Close()
			client := connect(t, upstream)
			defer client.Close()
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			done := make(chan error, 1)
			go func() { done <- client.Ask(ctx, func(string) error { close(progress); return nil }) }()
			await(t, started, "upstream not started")
			if partial {
				await(t, progress, "no partial text")
			}
			cancel()
			cancel()
			select {
			case err := <-done:
				if err == nil {
					t.Fatal("cancelled request became successful")
				}
			case <-time.After(time.Second):
				t.Fatal("cancel did not return")
			}
			await(t, closed, "upstream connection remained open")
		})
	}
}

func await(t *testing.T, done <-chan struct{}, message string) {
	t.Helper()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal(message)
	}
}
