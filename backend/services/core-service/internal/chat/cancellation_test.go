package chat

import (
	"context"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract/streamtest"
)

func TestCancellationReleasesUpstreamConnection(t *testing.T) {
	streamtest.CheckCancellation(t, func(t *testing.T, upstream *httptest.Server) streamtest.Client {
		agent, err := NewHTTP(HTTPConfig{URL: upstream.URL + "/chat", AuthMode: "bearer", BearerToken: "synthetic-token", Timeout: 2 * time.Second}, upstream.Client())
		if err != nil {
			t.Fatal(err)
		}
		q, err := chatcontract.Parse(strings.NewReader(`{"message":"Synthetic question"}`))
		if err != nil {
			t.Fatal(err)
		}
		return streamtest.Client{Close: func() { agent.Close() }, Ask: func(ctx context.Context, onText func(string) error) error {
			_, err := agent.AskStream(WithCitizen(ctx, "synthetic-citizen"), q, onText)
			return err
		}}
	})
}
