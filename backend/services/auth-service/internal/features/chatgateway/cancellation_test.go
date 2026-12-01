package chatgateway

import (
	"context"
	"crypto/x509"
	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestCancellationReleasesUpstreamConnection(t *testing.T) {
	for _, partial := range []bool{false, true} {
		t.Run(map[bool]string{false: "before text", true: "after text"}[partial], func(t *testing.T) {
			started, closed, progress := make(chan struct{}), make(chan struct{}), make(chan struct{})
			upstream := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Header.Get("Accept") != chatcontract.StreamMedia {
					t.Error("stream negotiation missing")
				}
				io.Copy(io.Discard, r.Body)
				close(started)
				if partial {
					w.Header().Set("Content-Type", chatcontract.StreamMedia)
					io.WriteString(w, "{\"v\":1,\"type\":\"text\",\"text\":\"Synthetic\"}\n")
					w.(http.Flusher).Flush()
				}
				select {
				case <-r.Context().Done():
					close(closed)
				case <-time.After(3 * time.Second):
				}
			}))
			defer upstream.Close()
			roots := x509.NewCertPool()
			roots.AddCert(upstream.Certificate())
			client, err := New(upstream.URL+"/api/chat/message", roots, 2*time.Second)
			if err != nil {
				t.Fatal(err)
			}
			defer client.Close()
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			done := make(chan error, 1)
			go func() {
				_, err := client.AskStream(ctx, "synthetic-token", []byte(`{"message":"Synthetic question"}`), func(string) error { close(progress); return nil })
				done <- err
			}()
			select {
			case <-started:
			case <-time.After(time.Second):
				t.Fatal("upstream not started")
			}
			if partial {
				select {
				case <-progress:
				case <-time.After(time.Second):
					t.Fatal("no partial text")
				}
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
			select {
			case <-closed:
			case <-time.After(time.Second):
				t.Fatal("upstream connection remained open")
			}
		})
	}
}
