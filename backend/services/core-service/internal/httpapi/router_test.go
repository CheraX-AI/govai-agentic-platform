package httpapi_test

import (
	"bytes"
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/authn"
	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/chat"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/httpapi"
	"github.com/gin-gonic/gin"
)

type fakeAgent struct {
	calls          int
	message        string
	conversationID string
	reply          chatcontract.Reply
	err            error
	panicCall      bool
}

func (f *fakeAgent) Ask(ctx context.Context, q chatcontract.Question) (chatcontract.Reply, error) {
	f.calls++
	f.message = q.Text()
	f.conversationID = q.ConversationID()
	if f.panicCall {
		panic("private upstream details")
	}

	return f.reply, f.err
}

type fixture struct {
	verifier *authn.Verifier
	router   http.Handler
	key      *rsa.PrivateKey
	issuer   string
	agent    *fakeAgent
	logs     *bytes.Buffer
}

func newFixture(t *testing.T) *fixture {
	t.Helper()

	return newFixtureWith(t, httpapi.Settings{Origins: []string{"https://web.example.test"}})
}

func newFixtureWith(t *testing.T, settings httpapi.Settings) *fixture {
	t.Helper()
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}

	keys := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_ = json.NewEncoder(w).Encode(
			map[string]any{
				"keys": []any{
					map[string]string{
						"kty": "RSA",
						"kid": "test",
						"use": "sig",
						"alg": "RS256",
						"n":   base64.RawURLEncoding.EncodeToString(key.N.Bytes()),
						"e":   "AQAB",
					},
				},
			},
		)
	}))
	t.Cleanup(keys.Close)
	issuer := keys.URL + "/realms/test"
	verifier, err := authn.New(
		authn.Config{Issuer: issuer, Audience: "govai-api", Clients: []string{"mobile"}},
		keys.Client(),
	)
	if err != nil {
		t.Fatal(err)
	}

	t.Cleanup(verifier.Close)
	agent := &fakeAgent{
		reply: chatcontract.Reply{
			Answer: "Synthetic answer only.",
			Sources: []chatcontract.Source{
				{Number: 1, Title: "Synthetic source", Page: 2, URL: "https://official.example.test/guide"},
			},
		},
	}
	logs := &bytes.Buffer{}
	router, err := httpapi.NewRouter(
		verifier,
		agent,
		slog.New(slog.NewJSONHandler(logs, nil)),
		settings,
	)
	if err != nil {
		t.Fatal(err)
	}

	return &fixture{
		verifier: verifier,
		router:   router,
		key:      key,
		issuer:   issuer,
		agent:    agent,
		logs:     logs,
	}
}

func (f *fixture) token(t *testing.T, overrides map[string]any) string {
	t.Helper()
	claims := map[string]any{
		"iss":            f.issuer,
		"aud":            []string{"govai-api"},
		"sub":            "synthetic-subject",
		"azp":            "mobile",
		"typ":            "Bearer",
		"iat":            time.Now().Unix(),
		"exp":            time.Now().Add(time.Minute).Unix(),
		"email_verified": true,
		"realm_access":   map[string]any{"roles": []string{"citizen"}},
	}
	for key, value := range overrides {
		claims[key] = value
	}

	header, _ := json.Marshal(map[string]string{"alg": "RS256", "kid": "test", "typ": "JWT"})
	body, _ := json.Marshal(claims)
	encoded := base64.RawURLEncoding.EncodeToString(header) + "." + base64.RawURLEncoding.EncodeToString(body)
	digest := sha256.Sum256([]byte(encoded))
	signature, err := rsa.SignPKCS1v15(rand.Reader, f.key, crypto.SHA256, digest[:])
	if err != nil {
		t.Fatal(err)
	}

	return encoded + "." + base64.RawURLEncoding.EncodeToString(signature)
}

func (f *fixture) send(token, body string) *httptest.ResponseRecorder {
	req := httptest.NewRequest(
		"POST",
		"https://core.test/api/chat/message?private_query=hidden",
		strings.NewReader(body),
	)
	req.Header.Set("Content-Type", "application/json")
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}

	w := httptest.NewRecorder()
	f.router.ServeHTTP(w, req)
	return w
}

func TestAuthenticationPrecedesMessageAndAgent(t *testing.T) {
	f := newFixture(t)
	for _, token := range []string{"", "invalid"} {
		if r := f.send(token, `{"message":"hello"}`); r.Code != 401 || f.agent.calls != 0 {
			t.Fatal("unauthorized request reached agent")
		}
	}

	for _, tc := range []struct {
		claims map[string]any
		status int
	}{
		{map[string]any{"iss": "https://wrong.example.test"}, 401},
		{map[string]any{"aud": []string{"other"}}, 401},
		{map[string]any{"azp": "other"}, 401},
		{map[string]any{"exp": time.Now().Add(-time.Minute).Unix()}, 401},
		{map[string]any{"email_verified": false}, 403},
		{map[string]any{"realm_access": map[string]any{"roles": []string{"staff"}}}, 403},
	} {
		if r := f.send(f.token(t, tc.claims), `{"message":"hello"}`); r.Code != tc.status ||
			f.agent.calls != 0 {
			t.Fatal("invalid identity reached agent")
		}
	}
}

func TestSuccessAndSafeMetadata(t *testing.T) {
	f := newFixture(t)
	token := f.token(t, nil)
	message := "கடவுச்சீட்டு private-question-marker"
	body, _ := json.Marshal(map[string]string{"message": message})
	r := f.send(token, string(body))
	if r.Code != 200 ||
		f.agent.calls != 1 ||
		f.agent.message != message ||
		r.Header().Get("Cache-Control") != "no-store" ||
		r.Header().Get("X-Request-ID") == "" {
		t.Fatal("valid citizen request failed")
	}

	var reply chatcontract.Reply
	if json.Unmarshal(r.Body.Bytes(), &reply) != nil ||
		reply.Answer != f.agent.reply.Answer ||
		reply.Sources[0] != f.agent.reply.Sources[0] {
		t.Fatal("response contract mismatch")
	}

	for _, secret := range []string{token, message, "private_query", "hidden", "synthetic-subject", f.agent.reply.Answer} {
		if strings.Contains(f.logs.String(), secret) {
			t.Fatal("private content logged")
		}
	}

	decoder := json.NewDecoder(bytes.NewReader(f.logs.Bytes()))
	var event map[string]any
	if decoder.Decode(&event) != nil ||
		len(event) != 8 ||
		event["route"] != "/api/chat/message" ||
		event["status"] != float64(200) {
		t.Fatal("invalid metadata log")
	}
}

func TestMessageFailures(t *testing.T) {
	f := newFixture(t)
	token := f.token(t, nil)
	for _, body := range []string{
		`{}`,
		`{"message":""}`,
		`{"message":[]}`,
		`{"message":"hi","message":"other"}`,
		`{"message":"hi","subject":"caller"}`,
	} {
		if r := f.send(token, body); r.Code != 400 || f.agent.calls != 0 {
			t.Fatal("invalid message reached agent")
		}
	}

	if r := f.send(token, strings.Repeat("x", chatcontract.MaxRequestBytes+1)); r.Code != 413 || f.agent.calls != 0 {
		t.Fatal("oversized message reached agent")
	}

	req := httptest.NewRequest("POST", "https://core.test/api/chat/message", strings.NewReader(`{"message":"hi"}`))
	req.Header.Set("Authorization", "Bearer "+token)
	req.Header.Set("Content-Type", "text/plain")
	w := httptest.NewRecorder()
	f.router.ServeHTTP(w, req)
	if w.Code != 415 {
		t.Fatal("wrong media type accepted")
	}
}

func TestAgentErrorsAreSafe(t *testing.T) {
	f := newFixture(t)
	token := f.token(t, nil)
	for _, tc := range []struct {
		err    error
		status int
	}{{errors.New("private upstream URL/password"), 503}, {context.DeadlineExceeded, 504}} {
		f.agent.err = tc.err
		r := f.send(token, `{"message":"hello"}`)
		if r.Code != tc.status || strings.Contains(r.Body.String(), "private") {
			t.Fatal("unsafe upstream error")
		}
	}

	f.agent.err = nil
	f.agent.reply = chatcontract.Reply{}
	if r := f.send(token, `{"message":"hello"}`); r.Code != 502 {
		t.Fatal("invalid answer accepted")
	}

	f.agent.panicCall = true
	if r := f.send(token, `{"message":"hello"}`); r.Code != 500 ||
		strings.Contains(r.Body.String(), "private") {
		t.Fatal("panic disclosure")
	}
}

func TestCORSAndHealth(t *testing.T) {
	f := newFixture(t)
	req := httptest.NewRequest("OPTIONS", "https://core.test/api/chat/message", nil)
	req.Header.Set("Origin", "https://web.example.test")
	req.Header.Set("Access-Control-Request-Method", "POST")
	req.Header.Set("Access-Control-Request-Headers", "Authorization, Content-Type")
	w := httptest.NewRecorder()
	f.router.ServeHTTP(w, req)
	if w.Code != 204 ||
		w.Header().Get("Access-Control-Allow-Origin") != "https://web.example.test" ||
		w.Header().Get("Access-Control-Allow-Credentials") != "" {
		t.Fatal("invalid preflight")
	}

	req.Header.Set("Origin", "https://other.test")
	w = httptest.NewRecorder()
	f.router.ServeHTTP(w, req)
	if w.Code != 403 || f.agent.calls != 0 {
		t.Fatal("origin bypass")
	}

	req = httptest.NewRequest("GET", "https://core.test/api/health", nil)
	w = httptest.NewRecorder()
	f.router.ServeHTTP(w, req)
	data, _ := io.ReadAll(w.Result().Body)
	if w.Code != 200 || !bytes.Contains(data, []byte("govai-core")) {
		t.Fatal("health failed")
	}
}

func TestChatTLSAndCookieOnlyRejection(t *testing.T) {
	f := newFixture(t)
	token := f.token(t, nil)
	req := httptest.NewRequest("POST", "http://core.test/api/chat/message", strings.NewReader(`{"message":"hello"}`))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+token)
	req.Header.Set("X-Forwarded-Proto", "https")
	w := httptest.NewRecorder()
	f.router.ServeHTTP(w, req)
	if w.Code != 426 || f.agent.calls != 0 {
		t.Fatal("plaintext request accepted")
	}

	req = httptest.NewRequest("POST", "https://core.test/api/chat/message", strings.NewReader(`{"message":"hello"}`))
	req.AddCookie(&http.Cookie{Name: "__Host-govai_session", Value: "synthetic-cookie"})
	req.Header.Set("Content-Type", "application/json")
	w = httptest.NewRecorder()
	f.router.ServeHTTP(w, req)
	if w.Code != 401 || f.agent.calls != 0 {
		t.Fatal("cookie authenticated at bearer core API")
	}
}

type blockingAgent struct {
	started chan struct{}
	release chan struct{}
	calls   atomic.Int32
}

func (a *blockingAgent) Ask(ctx context.Context, q chatcontract.Question) (chatcontract.Reply, error) {
	a.calls.Add(1)
	a.started <- struct{}{}
	select {
	case <-a.release:
		return chatcontract.Reply{Answer: "Synthetic bounded test reply."}, nil
	case <-ctx.Done():
		return chatcontract.Reply{}, ctx.Err()
	}
}

func TestChatBoundsConcurrentRequests(t *testing.T) {
	t.Run("default 8", func(t *testing.T) { checkConcurrencyBound(t, httpapi.Settings{}, 8) })
	t.Run("configured 2", func(t *testing.T) { checkConcurrencyBound(t, httpapi.Settings{MaxConcurrent: 2}, 2) })
}

func TestRouterRejectsInvalidSettings(t *testing.T) {
	f := newFixture(t)
	logger := slog.New(slog.NewJSONHandler(io.Discard, nil))
	for _, s := range []httpapi.Settings{
		{MaxConcurrent: -1},
		{MaxConcurrent: 65},
		{Timeout: 500 * time.Millisecond},
		{Timeout: 2 * time.Minute},
	} {
		if _, err := httpapi.NewRouter(f.verifier, &blockingAgent{}, logger, s); err == nil {
			t.Fatalf("invalid settings accepted: %+v", s)
		}
	}
}

func checkConcurrencyBound(t *testing.T, settings httpapi.Settings, limit int) {
	f := newFixture(t)
	agent := &blockingAgent{started: make(chan struct{}, limit), release: make(chan struct{})}
	var release sync.Once
	defer release.Do(func() { close(agent.release) })
	router, err := httpapi.NewRouter(
		f.verifier,
		agent,
		slog.New(slog.NewJSONHandler(io.Discard, nil)),
		settings,
	)
	if err != nil {
		t.Fatal(err)
	}

	f.router = router
	token := f.token(t, nil)
	results := make(chan int, limit)
	for i := 0; i < limit; i++ {
		go func() { results <- f.send(token, `{"message":"synthetic question"}`).Code }()
	}

	for i := 0; i < limit; i++ {
		select {
		case <-agent.started:
		case <-time.After(3 * time.Second):
			t.Fatal("requests did not start")
		}
	}

	response := f.send(token, `{"message":"synthetic question"}`)
	if response.Code != 503 || response.Header().Get("Retry-After") != "1" || agent.calls.Load() != int32(limit) {
		t.Fatal("concurrency bound failed")
	}

	release.Do(func() { close(agent.release) })
	for i := 0; i < limit; i++ {
		select {
		case status := <-results:
			if status != 200 {
				t.Fatal("admitted request failed")
			}
		case <-time.After(3 * time.Second):
			t.Fatal("admitted requests did not finish")
		}
	}
}

// agent-service owns conversations; core only forwards the citizen's ID and maps the agent's answer.
func TestConversationIDGoesToTheAgentUnchanged(t *testing.T) {
	f := newFixture(t)
	id := "3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"
	f.agent.reply.ConversationID = id
	r := f.send(f.token(t, nil), `{"message":"hello","conversation_id":"`+id+`"}`)
	var reply chatcontract.Reply
	if r.Code != 200 || f.agent.conversationID != id || json.Unmarshal(r.Body.Bytes(), &reply) != nil || reply.ConversationID != id {
		t.Fatal("conversation ID not passed through")
	}
}

func TestNewConversationIDComesFromTheAgent(t *testing.T) {
	f := newFixture(t)
	f.agent.reply.ConversationID = "01936f3e-7b2a-7c4d-9e5f-0a1b2c3d4e5f"
	r := f.send(f.token(t, nil), `{"message":"hello"}`)
	var reply chatcontract.Reply
	if r.Code != 200 || f.agent.conversationID != "" || json.Unmarshal(r.Body.Bytes(), &reply) != nil ||
		reply.ConversationID != "01936f3e-7b2a-7c4d-9e5f-0a1b2c3d4e5f" {
		t.Fatal("agent conversation ID not returned")
	}
}

func TestAgentConversationErrorsAreMapped(t *testing.T) {
	f := newFixture(t)
	token := f.token(t, nil)
	body := `{"message":"hello","conversation_id":"3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"}`
	for _, tc := range []struct {
		err          error
		status       int
		code, header string
	}{
		{chat.ErrNotFound, 404, "conversation_not_found", ""},
		{chat.ErrBusy, 503, "answer_pending", "2"},
	} {
		f.agent.err = tc.err
		r := f.send(token, body)
		var got map[string]string
		if r.Code != tc.status || json.Unmarshal(r.Body.Bytes(), &got) != nil || got["code"] != tc.code ||
			r.Header().Get("Retry-After") != tc.header {
			t.Fatalf("%v not mapped: status=%d", tc.err, r.Code)
		}
	}
}

func TestReplyInAnotherConversationIsRejected(t *testing.T) {
	f := newFixture(t)
	f.agent.reply.ConversationID = "01936f3e-7b2a-7c4d-9e5f-0a1b2c3d4e5f"
	r := f.send(f.token(t, nil), `{"message":"hello","conversation_id":"3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"}`)
	if r.Code != 502 {
		t.Fatal("answer for another conversation accepted")
	}
}

const resendBody = `{"message":"hello","conversation_id":"3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34","message_id":"8d0c5a8e-2f4b-4c1a-9e3d-7b6a5f4e3d2c"}`

// slowAgent blocks its first `blocked` calls until the request ends, answers the rest, and records every call.
type slowAgent struct {
	mu         sync.Mutex
	blocked    int
	calls      int
	messageIDs []string
	convIDs    []string
	errs       []error
	entered    chan struct{}
}

func newSlowAgent(blocked int) *slowAgent {
	return &slowAgent{blocked: blocked, entered: make(chan struct{}, 8)}
}

func (a *slowAgent) Ask(ctx context.Context, q chatcontract.Question) (chatcontract.Reply, error) {
	a.mu.Lock()
	a.calls++
	call := a.calls
	a.messageIDs = append(a.messageIDs, q.MessageID())
	a.convIDs = append(a.convIDs, q.ConversationID())
	a.mu.Unlock()
	a.entered <- struct{}{}
	if call > a.blocked {
		return chatcontract.Reply{Answer: "Synthetic answer only.", ConversationID: q.ConversationID()}, nil
	}

	<-ctx.Done()
	a.mu.Lock()
	a.errs = append(a.errs, ctx.Err())
	a.mu.Unlock()
	return chatcontract.Reply{}, ctx.Err()
}

func (a *slowAgent) snapshot() (int, []string, []string, []error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.calls, append([]string(nil), a.messageIDs...), append([]string(nil), a.convIDs...), append([]error(nil), a.errs...)
}

// routerWith is the fixture's router with another agent and a 1s chat budget.
func routerWith(t *testing.T, f *fixture, agent chat.Agent) http.Handler {
	t.Helper()
	router, err := httpapi.NewRouter(
		f.verifier,
		agent,
		slog.New(slog.NewJSONHandler(io.Discard, nil)),
		httpapi.Settings{Origins: []string{"https://web.example.test"}, Timeout: time.Second},
	)
	if err != nil {
		t.Fatal(err)
	}

	return router
}

func sendWith(ctx context.Context, router http.Handler, token, body string) *httptest.ResponseRecorder {
	req := httptest.NewRequest("POST", "https://core.test/api/chat/message", strings.NewReader(body)).WithContext(ctx)
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+token)
	w := httptest.NewRecorder()
	router.ServeHTTP(w, req)
	return w
}

func TestTimedOutChatIs504AndTheAgentIsCalledOnce(t *testing.T) {
	f := newFixture(t)
	agent := newSlowAgent(1)
	r := sendWith(context.Background(), routerWith(t, f, agent), f.token(t, nil), resendBody)
	var got map[string]string
	if r.Code != 504 || json.Unmarshal(r.Body.Bytes(), &got) != nil || got["code"] != "chat_timeout" {
		t.Fatalf("timeout not mapped: status=%d", r.Code)
	}

	// The app resends after a 504; core-service itself never asks twice
	calls, _, _, errs := agent.snapshot()
	if calls != 1 || len(errs) != 1 || !errors.Is(errs[0], context.DeadlineExceeded) {
		t.Fatalf("agent called %d times, errors %v", calls, errs)
	}
}

func TestClientDisconnectCancelsTheAgentCall(t *testing.T) {
	f := newFixture(t)
	agent := newSlowAgent(1)
	router := routerWith(t, f, agent)
	token := f.token(t, nil)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan *httptest.ResponseRecorder, 1)
	go func() { done <- sendWith(ctx, router, token, resendBody) }()

	// The client leaves while the agent is answering
	select {
	case <-agent.entered:
	case <-time.After(5 * time.Second):
		t.Fatal("agent not called")
	}
	cancel()
	select {
	case <-done:
	case <-time.After(5 * time.Second):
		t.Fatal("request not ended by the disconnect")
	}

	calls, _, _, errs := agent.snapshot()
	if calls != 1 || len(errs) != 1 || !errors.Is(errs[0], context.Canceled) {
		t.Fatalf("agent call not cancelled once: calls=%d errors=%v", calls, errs)
	}
}

func TestResendAfterTimeoutReachesTheAgentWithTheSameMessageID(t *testing.T) {
	f := newFixture(t)
	agent := newSlowAgent(1)
	router := routerWith(t, f, agent)
	token := f.token(t, nil)
	first := sendWith(context.Background(), router, token, resendBody)
	resent := sendWith(context.Background(), router, token, resendBody)

	var reply chatcontract.Reply
	calls, messageIDs, convIDs, _ := agent.snapshot()
	if first.Code != 504 || resent.Code != 200 || json.Unmarshal(resent.Body.Bytes(), &reply) != nil ||
		reply.Answer != "Synthetic answer only." || calls != 2 {
		t.Fatalf("resend not answered: first=%d resent=%d calls=%d", first.Code, resent.Code, calls)
	}

	if messageIDs[0] != "8d0c5a8e-2f4b-4c1a-9e3d-7b6a5f4e3d2c" || messageIDs[1] != messageIDs[0] ||
		convIDs[0] != "3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34" || convIDs[1] != convIDs[0] {
		t.Fatalf("resend changed the IDs: %v %v", messageIDs, convIDs)
	}
}

type mintCall struct {
	issuer, subject, requestID string
	expires                    time.Time
}

type fakeMinter struct {
	calls []mintCall
	err   error
}

func (m *fakeMinter) Mint(issuer, subject, requestID string, expires time.Time) (string, error) {
	m.calls = append(m.calls, mintCall{issuer, subject, requestID, expires})

	return "v1.synthetic.ticket", m.err
}

type fakeInternal struct{}

func (f *fakeInternal) MountInternal(routes gin.IRoutes, guard func(scope string) gin.HandlerFunc) {
	routes.GET("/internal/v1/ping", guard("profile:read"), func(c *gin.Context) { c.Status(204) })
}

func fakeGuard(scope string) gin.HandlerFunc {
	return func(c *gin.Context) { c.Next() }
}

func TestChatMintsOneTicketForTheCitizenWithinTheBudget(t *testing.T) {
	minter := &fakeMinter{}
	f := newFixtureWith(t, httpapi.Settings{Tickets: minter, Timeout: 20 * time.Second})

	started := time.Now()
	r := f.send(f.token(t, nil), `{"message":"hello"}`)

	if r.Code != 200 || len(minter.calls) != 1 {
		t.Fatalf("got status %d and %d mints", r.Code, len(minter.calls))
	}

	call := minter.calls[0]
	if call.issuer != f.issuer || call.subject != "synthetic-subject" || call.requestID == "" {
		t.Fatal("the ticket does not name the verified citizen and request")
	}

	if call.expires.Before(started) || call.expires.After(started.Add(21*time.Second)) {
		t.Fatal("the ticket does not expire with the chat budget")
	}
}

func TestChatStillAnswersWhenTheTicketCannotBeMinted(t *testing.T) {
	minter := &fakeMinter{err: errors.New("synthetic")}
	f := newFixtureWith(t, httpapi.Settings{Tickets: minter})

	if r := f.send(f.token(t, nil), `{"message":"hello"}`); r.Code != 200 || len(minter.calls) != 1 {
		t.Fatal("a mint failure must not fail the chat")
	}
}

func TestInternalRoutesNeedAGuard(t *testing.T) {
	f := newFixture(t)
	_, err := httpapi.NewRouter(f.verifier, f.agent, nil, httpapi.Settings{Internal: []httpapi.InternalRoutes{&fakeInternal{}}})
	if err == nil {
		t.Fatal("internal routes without a guard must be refused")
	}
}

func TestInternalRoutesAreMounted(t *testing.T) {
	f := newFixture(t)
	router, err := httpapi.NewRouter(f.verifier, f.agent, nil, httpapi.Settings{Internal: []httpapi.InternalRoutes{&fakeInternal{}}, Guard: fakeGuard})
	if err != nil {
		t.Fatal(err)
	}

	w := httptest.NewRecorder()
	router.ServeHTTP(w, httptest.NewRequest("GET", "https://core.test/internal/v1/ping", nil))
	if w.Code != 204 {
		t.Fatalf("got %d", w.Code)
	}
}
