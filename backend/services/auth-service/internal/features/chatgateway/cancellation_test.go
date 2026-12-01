package chatgateway

import (
	"context"
	"crypto/x509"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract/streamtest"
)

func TestCancellationReleasesUpstreamConnection(t *testing.T) {
	streamtest.CheckCancellation(t, func(t *testing.T, upstream *httptest.Server) streamtest.Client {
		roots := x509.NewCertPool()
		roots.AddCert(upstream.Certificate())
		client, err := New(upstream.URL+"/api/chat/message", roots, 2*time.Second)
		if err != nil {
			t.Fatal(err)
		}
		return streamtest.Client{Close: func() { client.Close() }, Ask: func(ctx context.Context, onText func(string) error) error {
			_, err := client.AskStream(ctx, "synthetic-token", []byte(`{"message":"Synthetic question"}`), onText)
			return err
		}}
	})
}
