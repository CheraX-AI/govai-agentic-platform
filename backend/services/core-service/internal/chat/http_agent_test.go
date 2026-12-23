package chat

import (
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
)

func question(t *testing.T) chatcontract.Question {
	t.Helper()
	q, err := chatcontract.Parse(strings.NewReader(`{"message":"தமிழ் synthetic question"}`))
	if err != nil {
		t.Fatal(err)
	}

	return q
}

func citizen() context.Context {
	return WithCitizen(context.Background(), "synthetic-subject")
}

func TestHTTPAgentPayloadAndServiceAuthentication(t *testing.T) {
	var requests atomic.Int32
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		if r.Method != "POST" ||
			r.URL.Path != "/chat" ||
			r.URL.RawQuery != "" ||
			r.Header.Get("Authorization") != "Bearer synthetic-service-secret" ||
			r.Header.Get("X-GovAI-Citizen") != "synthetic-subject" ||
			r.Header.Get("Cookie") != "" ||
			r.Header.Get("Accept") != "application/json" {
			t.Error("incorrect agent request")
		}

		var body map[string]string
		if json.NewDecoder(r.Body).Decode(&body) != nil ||
			len(body) != 1 ||
			body["message"] != "தமிழ் synthetic question" {
			t.Error("incorrect question envelope")
		}

		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		_, _ = io.WriteString(
			w,
			`{"answer":"Synthetic response.","sources":[{"number":1,"title":"Synthetic source","url":"https://official.example.test/doc?lang=ta#section"}]}`,
		)
	}))
	defer server.Close()
	cfg := HTTPConfig{
		URL:         server.URL + "/chat",
		AuthMode:    "bearer",
		BearerToken: "synthetic-service-secret",
		Timeout:     time.Second,
	}
	agent, err := NewHTTP(cfg, server.Client())
	if err != nil {
		t.Fatal(err)
	}

	defer agent.Close()
	reply, err := agent.Ask(citizen(), question(t))
	if err != nil ||
		reply.Answer != "Synthetic response." ||
		len(reply.Sources) != 1 ||
		reply.Sources[0].URL != "https://official.example.test/doc?lang=ta#section" ||
		requests.Load() != 1 {
		t.Fatal("transport failed or changed response")
	}

	encoded, _ := json.Marshal(agent)
	if strings.Contains(string(encoded)+fmt.Sprintf("%+v %#v %+v", agent, agent, cfg), cfg.BearerToken) {
		t.Fatal("service secret disclosure")
	}
}

func TestHTTPAgentRejectsUnsafeConfiguration(t *testing.T) {
	for _, cfg := range []HTTPConfig{
		{URL: "http://127.0.0.1:8002/chat", AuthMode: "none", Timeout: time.Second},
		{URL: "http://agent.example.test/chat", AuthMode: "bearer", BearerToken: "synthetic", Timeout: time.Second},
		{URL: "https://agent.example.test/chat", AuthMode: "none", Timeout: time.Second},
		{
			URL:         "https://user:pass@agent.example.test/chat",
			AuthMode:    "bearer",
			BearerToken: "synthetic",
			Timeout:     time.Second,
		},
		{
			URL:         "https://agent.example.test/chat?url=caller",
			AuthMode:    "bearer",
			BearerToken: "synthetic",
			Timeout:     time.Second,
		},
		{
			URL:         "https://agent.example.test/chat#fragment",
			AuthMode:    "bearer",
			BearerToken: "synthetic",
			Timeout:     time.Second,
		},
		{
			URL:         "https://agent.example.test/a/../chat",
			AuthMode:    "bearer",
			BearerToken: "synthetic",
			Timeout:     time.Second,
		},
		{
			URL:         "https://agent.example.test/chat",
			AuthMode:    "bearer",
			BearerToken: "bad\r\nheader",
			Timeout:     time.Second,
		},
	} {
		if _, err := NewHTTP(cfg, &http.Client{}); err == nil {
			t.Fatal("unsafe config accepted")
		}
	}

	cfg := HTTPConfig{URL: "https://127.0.0.1/chat", AuthMode: "none", Timeout: time.Second}
	if _, err := NewHTTP(
		cfg,
		&http.Client{Transport: &http.Transport{TLSClientConfig: &tls.Config{InsecureSkipVerify: true}}},
	); err == nil {
		t.Fatal("TLS bypass accepted")
	}
}

func TestHTTPAgentDoesNotFollowRedirectOrRetry(t *testing.T) {
	var forwarded, requests atomic.Int32
	target := httptest.NewServer(
		http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {

			forwarded.Add(1)
			w.WriteHeader(200)
		}),
	)
	defer target.Close()
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		w.Header().Set("Location", target.URL+"/capture")
		w.WriteHeader(307)
	}))
	defer server.Close()
	agent, err := NewHTTP(
		HTTPConfig{
			URL:         server.URL + "/chat",
			AuthMode:    "bearer",
			BearerToken: "synthetic-service-secret",
			Timeout:     time.Second,
		},
		server.Client(),
	)
	if err != nil {
		t.Fatal(err)
	}

	defer agent.Close()
	if _, err = agent.Ask(citizen(), question(t)); !errors.Is(err, ErrResponse) ||
		requests.Load() != 1 ||
		forwarded.Load() != 0 {
		t.Fatal("redirect or retry occurred")
	}
}

func TestHTTPAgentTimeoutCancellationAndTLS(t *testing.T) {
	server := httptest.NewTLSServer(
		http.HandlerFunc(
			func(w http.ResponseWriter, r *http.Request) {

				_, _ = io.Copy(io.Discard, r.Body)
				<-r.Context().Done()
			},
		),
	)
	defer server.Close()
	cfg := HTTPConfig{URL: server.URL + "/chat", AuthMode: "none", Timeout: 50 * time.Millisecond}
	agent, err := NewHTTP(cfg, server.Client())
	if err != nil {
		t.Fatal(err)
	}

	defer agent.Close()
	if _, err = agent.Ask(citizen(), question(t)); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatal("timeout not enforced")
	}

	ctx, cancel := context.WithCancel(citizen())
	cancel()
	if _, err = agent.Ask(ctx, question(t)); !errors.Is(err, context.Canceled) {
		t.Fatal("cancellation not propagated")
	}

	untrusted, err := NewHTTP(cfg, &http.Client{})
	if err != nil {
		t.Fatal(err)
	}

	defer untrusted.Close()
	if _, err = untrusted.Ask(citizen(), question(t)); err == nil {
		t.Fatal("untrusted certificate accepted")
	}
}

func TestHTTPAgentResponseFailures(t *testing.T) {
	for _, tc := range []struct {
		name        string
		status      int
		media, body string
		want        error
	}{
		{"status", 500, "application/json", `{"error":"private backend details"}`, ErrUnavailable},
		{"rate", 429, "application/json", `{}`, ErrUnavailable},
		{"auth", 401, "application/json", `{}`, ErrResponse},
		{"busy", 409, "application/json", `{"detail":"private"}`, ErrBusy},
		{"no conversation named", 404, "application/json", `{}`, ErrResponse},
		{"media", 200, "text/html", `<p>private</p>`, ErrResponse},
		{"invalid", 200, "application/json", `{"answer":`, ErrResponse},
		{"empty", 200, "application/json", `{"answer":" "}`, ErrResponse},
		{"duplicate", 200, "application/json", `{"answer":"a","answer":"b"}`, ErrResponse},
		{"overflow", 200, "application/json", strings.Repeat("x", chatcontract.MaxResponseBytes+1), ErrResponse},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var count atomic.Int32
			server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				count.Add(1)
				w.Header().Set("Content-Type", tc.media)
				w.WriteHeader(tc.status)
				_, _ = io.WriteString(w, tc.body)
			}))
			defer server.Close()
			agent, err := NewHTTP(
				HTTPConfig{URL: server.URL + "/chat", AuthMode: "none", Timeout: time.Second},
				server.Client(),
			)
			if err != nil {
				t.Fatal(err)
			}

			defer agent.Close()
			if _, err = agent.Ask(citizen(), question(t)); !errors.Is(err, tc.want) ||
				count.Load() != 1 ||
				strings.Contains(err.Error(), "private") {
				t.Fatal("response failure not safely handled")
			}
		})
	}
}

func TestHTTPAgentForwardsTheConversationAndMapsNotFound(t *testing.T) {
	var sent atomic.Value
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var body map[string]string
		_ = json.NewDecoder(r.Body).Decode(&body)
		sent.Store(body["conversation_id"])
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(404)
		_, _ = io.WriteString(w, `{"detail":"Conversation not found."}`)
	}))
	defer server.Close()
	agent, err := NewHTTP(HTTPConfig{URL: server.URL + "/chat", AuthMode: "none", Timeout: time.Second}, server.Client())
	if err != nil {
		t.Fatal(err)
	}

	defer agent.Close()
	q, err := chatcontract.Parse(strings.NewReader(`{"message":"synthetic","conversation_id":"3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"}`))
	if err != nil {
		t.Fatal(err)
	}

	if _, err = agent.Ask(citizen(), q); !errors.Is(err, ErrNotFound) || sent.Load() != "3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34" {
		t.Fatal("conversation not forwarded or 404 not mapped")
	}
}

func TestHTTPAgentNeverCallsWithoutACitizen(t *testing.T) {
	var requests atomic.Int32
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { requests.Add(1) }))
	defer server.Close()
	agent, err := NewHTTP(HTTPConfig{URL: server.URL + "/chat", AuthMode: "none", Timeout: time.Second}, server.Client())
	if err != nil {
		t.Fatal(err)
	}

	defer agent.Close()
	for _, ctx := range []context.Context{
		context.Background(),
		WithCitizen(context.Background(), ""),
		WithCitizen(context.Background(), "has space"),
		WithCitizen(context.Background(), strings.Repeat("x", 256)),
	} {
		if _, err = agent.Ask(ctx, question(t)); !errors.Is(err, ErrUnavailable) {
			t.Fatal("agent called without a valid citizen")
		}
	}

	if requests.Load() != 0 {
		t.Fatal("request sent without a citizen")
	}
}

func TestHTTPAgentForwardsTheMessageIDAndTheTimeBudget(t *testing.T) {
	var sent atomic.Value
	var budget atomic.Value
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var body map[string]string
		_ = json.NewDecoder(r.Body).Decode(&body)
		sent.Store(body["message_id"])
		budget.Store(r.Header.Get("X-GovAI-Budget-Ms"))
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, `{"answer":"Synthetic answer.","conversation_id":"3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"}`)
	}))
	defer server.Close()
	agent, err := NewHTTP(HTTPConfig{URL: server.URL + "/chat", AuthMode: "none", Timeout: 20 * time.Second}, server.Client())
	if err != nil {
		t.Fatal(err)
	}

	defer agent.Close()
	q, err := chatcontract.Parse(strings.NewReader(`{"message":"synthetic","conversation_id":"3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34","message_id":"8d0c5a8e-2f4b-4c1a-9e3d-7b6a5f4e3d2c"}`))
	if err != nil {
		t.Fatal(err)
	}

	ctx, cancel := context.WithTimeout(citizen(), 10*time.Second)
	defer cancel()
	if _, err = agent.Ask(ctx, q); err != nil || sent.Load() != "8d0c5a8e-2f4b-4c1a-9e3d-7b6a5f4e3d2c" {
		t.Fatalf("message_id not forwarded: %v", err)
	}

	// 10s caller deadline minus the 1.5s margin, never above it
	ms, err := strconv.Atoi(budget.Load().(string))
	if err != nil || ms <= 7000 || ms > 8500 {
		t.Fatalf("budget header %q", budget.Load())
	}
}

// resendQuestion is a question as the apps send it, with their own conversation and message IDs.
func resendQuestion(t *testing.T) chatcontract.Question {
	t.Helper()
	q, err := chatcontract.Parse(strings.NewReader(`{"message":"synthetic","conversation_id":"3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34","message_id":"8d0c5a8e-2f4b-4c1a-9e3d-7b6a5f4e3d2c"}`))
	if err != nil {
		t.Fatal(err)
	}

	return q
}

func TestHTTPAgentTimedOutAskIsNotRetried(t *testing.T) {
	var requests atomic.Int32
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		_, _ = io.Copy(io.Discard, r.Body)
		<-r.Context().Done()
	}))
	defer server.Close()
	agent, err := NewHTTP(HTTPConfig{URL: server.URL + "/chat", AuthMode: "none", Timeout: 50 * time.Millisecond}, server.Client())
	if err != nil {
		t.Fatal(err)
	}

	defer agent.Close()
	if _, err = agent.Ask(citizen(), resendQuestion(t)); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("timeout not reported: %v", err)
	}

	// The app resends the question itself; core-service never asks twice
	time.Sleep(100 * time.Millisecond)
	if requests.Load() != 1 {
		t.Fatalf("agent asked %d times", requests.Load())
	}
}

func TestHTTPAgentCancelledAskReachesTheAgentAndIsNotRetried(t *testing.T) {
	var requests atomic.Int32
	arrived := make(chan struct{}, 1)
	gone := make(chan struct{}, 1)
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		_, _ = io.Copy(io.Discard, r.Body)
		arrived <- struct{}{}
		<-r.Context().Done()
		gone <- struct{}{}
	}))
	defer server.Close()
	agent, err := NewHTTP(HTTPConfig{URL: server.URL + "/chat", AuthMode: "none", Timeout: 5 * time.Second}, server.Client())
	if err != nil {
		t.Fatal(err)
	}

	defer agent.Close()
	ctx, cancel := context.WithCancel(citizen())
	defer cancel()
	go func() {
		<-arrived
		cancel()
	}()
	if _, err = agent.Ask(ctx, resendQuestion(t)); !errors.Is(err, context.Canceled) {
		t.Fatalf("cancellation not reported: %v", err)
	}

	// The agent sees the caller leave; the agent-service still saves its answer on its own
	select {
	case <-gone:
	case <-time.After(5 * time.Second):
		t.Fatal("agent request not cancelled")
	}

	if requests.Load() != 1 {
		t.Fatalf("agent asked %d times", requests.Load())
	}
}

func TestHTTPAgentResendForwardsTheSameMessageID(t *testing.T) {
	var requests atomic.Int32
	var bodies [2]atomic.Value
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		n := requests.Add(1)
		var body map[string]string
		_ = json.NewDecoder(r.Body).Decode(&body)
		if n <= 2 {
			bodies[n-1].Store(body)
		}

		// The first ask outlives core-service's timeout; the resend gets the saved answer
		if n == 1 {
			<-r.Context().Done()
			return
		}

		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, `{"answer":"Synthetic answer.","conversation_id":"3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"}`)
	}))
	defer server.Close()
	agent, err := NewHTTP(HTTPConfig{URL: server.URL + "/chat", AuthMode: "none", Timeout: 100 * time.Millisecond}, server.Client())
	if err != nil {
		t.Fatal(err)
	}

	defer agent.Close()
	if _, err = agent.Ask(citizen(), resendQuestion(t)); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("first ask did not time out: %v", err)
	}

	reply, err := agent.Ask(citizen(), resendQuestion(t))
	if err != nil || reply.Answer != "Synthetic answer." || requests.Load() != 2 {
		t.Fatalf("resend failed: %v", err)
	}

	first, _ := bodies[0].Load().(map[string]string)
	second, _ := bodies[1].Load().(map[string]string)
	if first["message_id"] != "8d0c5a8e-2f4b-4c1a-9e3d-7b6a5f4e3d2c" ||
		second["message_id"] != first["message_id"] ||
		second["conversation_id"] != first["conversation_id"] ||
		second["message"] != first["message"] {
		t.Fatalf("resend changed the question: %v %v", first, second)
	}
}

func askWithTicketHeader(t *testing.T, ctx context.Context) (string, bool) {
	t.Helper()
	var ticket string
	var present bool
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		values, ok := r.Header["X-Govai-Citizen-Ticket"]
		present = ok
		if ok {
			ticket = values[0]
		}

		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		_, _ = io.WriteString(w, `{"answer":"Synthetic response.","sources":[]}`)
	}))
	defer server.Close()
	agent, err := NewHTTP(HTTPConfig{URL: server.URL + "/chat", AuthMode: "bearer", BearerToken: "synthetic-service-secret", Timeout: time.Second}, server.Client())
	if err != nil {
		t.Fatal(err)
	}

	defer agent.Close()
	if _, err := agent.Ask(ctx, question(t)); err != nil {
		t.Fatal(err)
	}

	return ticket, present
}

func TestHTTPAgentForwardsTheCitizenTicket(t *testing.T) {
	ticket, present := askWithTicketHeader(t, WithTicket(citizen(), "v1.synthetic.ticket"))
	if !present || ticket != "v1.synthetic.ticket" {
		t.Fatal("the ticket was not forwarded")
	}
}

func TestHTTPAgentSendsNoTicketWhenNoneWasMinted(t *testing.T) {
	if _, present := askWithTicketHeader(t, citizen()); present {
		t.Fatal("no ticket header expected")
	}
}

func TestHTTPAgentDropsAnUnsafeTicket(t *testing.T) {
	if _, present := askWithTicketHeader(t, WithTicket(citizen(), "has a space")); present {
		t.Fatal("an unsafe ticket must not be sent")
	}
}
