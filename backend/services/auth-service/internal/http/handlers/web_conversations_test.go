package handler_test

import (
	"crypto/x509"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/chatgateway"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/http/handlers"
)

const (
	historyID   = "3f2b8c1e-9a4d-4f6b-8c2e-1d7a5b9e0f34"
	historyTime = `"2026-11-22T09:00:00Z"`
)

type coreCall struct{ method, path, query, auth string }

// historyServer is a fake core: it records each call and answers with the given status and body.
func historyServer(t *testing.T, status int, body string) (*httptest.Server, *[]coreCall) {
	t.Helper()
	calls := &[]coreCall{}
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		*calls = append(*calls, coreCall{r.Method, r.URL.Path, r.URL.RawQuery, r.Header.Get("Authorization")})
		if r.Header.Get("Cookie") != "" || r.Header.Get("X-CSRF-Token") != "" {
			t.Error("browser credentials forwarded to core")
		}

		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(status)
		_, _ = io.WriteString(w, body)
	}))
	t.Cleanup(server.Close)
	return server, calls
}

func historyRouter(t *testing.T, server *httptest.Server, session *chatSessionDouble, enable bool) http.Handler {
	t.Helper()
	roots := x509.NewCertPool()
	roots.AddCert(server.Certificate())
	client, err := chatgateway.New(server.URL+"/api/chat/message", roots, time.Second)
	if err != nil {
		t.Fatal(err)
	}

	t.Cleanup(client.Close)
	limit, err := handler.NewLocalRegistrationLimiter(handler.RegistrationLimitConfig{
		Key: make([]byte, 32), IPAttempts: 60, EmailAttempts: 1, IPWindow: time.Minute,
		EmailWindow: time.Minute, MaxKeys: 10, MaxConcurrent: 3,
	})
	if err != nil {
		t.Fatal(err)
	}

	h, err := handler.NewWebSessionHandler(session, limit, "https://govai.test")
	if err != nil {
		t.Fatal(err)
	}

	if enable {
		if err := h.EnableChat(client); err != nil {
			t.Fatal(err)
		}

		if err := h.EnableConversations(client); err != nil {
			t.Fatal(err)
		}
	}

	return handler.NewRouter(handler.RouterOptions{WebSessions: h})
}

func historyPost(router http.Handler, body string, edit func(*http.Request)) *httptest.ResponseRecorder {
	req := httptest.NewRequest("POST", "https://govai.test/api/v1/web/conversations", strings.NewReader(body))
	req.RemoteAddr = "127.0.0.1:1234"
	req.Header.Set("Origin", "https://govai.test")
	req.Header.Set("X-GovAI-Web", "1")
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-CSRF-Token", syntheticWebSecret)
	req.AddCookie(&http.Cookie{Name: handler.WebSessionCookie, Value: syntheticWebSecret})
	if edit != nil {
		edit(req)
	}

	w := httptest.NewRecorder()
	router.ServeHTTP(w, req)
	return w
}

func TestWebConversationsActions(t *testing.T) {
	list := `{"conversations":[{"id":"` + historyID + `","title":"Passport","created_at":` + historyTime + `,"last_turn_at":` + historyTime + `}],"next_offset":20}`
	turns := `{"turns":[{"seq":2,"question":"Q?","answer":"A.","created_at":` + historyTime + `,"answered_at":` + historyTime +
		`,"blocks_version":1,"blocks":[{"type":"steps","items":[{"text":"One"},{"text":"Two"}]}]}],"next_before":2}`
	for name, tc := range map[string]struct {
		status       int
		core         string
		body         string
		want         int
		method, path string
		query        string
		contains     string
	}{
		"list":           {200, list, `{"action":"list","offset":0,"limit":20}`, 200, "GET", "/api/chat/conversations", "limit=20&offset=0", `"next_offset":20`},
		"list defaults":  {200, list, `{"action":"list"}`, 200, "GET", "/api/chat/conversations", "limit=20&offset=0", `"title":"Passport"`},
		"turns":          {200, turns, `{"action":"turns","conversation_id":"` + historyID + `","before":5,"limit":30}`, 200, "GET", "/api/chat/conversations/" + historyID + "/turns", "before=5&limit=30", `"blocks_version":1,"blocks":[{"type":"steps"`},
		"turns newest":   {200, turns, `{"action":"turns","conversation_id":"` + historyID + `","limit":30}`, 200, "GET", "/api/chat/conversations/" + historyID + "/turns", "limit=30", `"next_before":2`},
		"delete":         {204, ``, `{"action":"delete","conversation_id":"` + historyID + `"}`, 204, "DELETE", "/api/chat/conversations/" + historyID, "", ""},
		"not owned":      {404, `{"error":"Conversation not found.","code":"conversation_not_found"}`, `{"action":"turns","conversation_id":"` + historyID + `"}`, 404, "GET", "/api/chat/conversations/" + historyID + "/turns", "limit=20", "conversation_not_found"},
		"core 404 route": {404, `{"code":"route_not_found"}`, `{"action":"delete","conversation_id":"` + historyID + `"}`, 503, "DELETE", "/api/chat/conversations/" + historyID, "", "history_unavailable"},
		"core busy":      {503, `{"code":"history_busy"}`, `{"action":"list"}`, 503, "GET", "/api/chat/conversations", "limit=20&offset=0", "history_unavailable"},
		"core timeout":   {504, `{}`, `{"action":"list"}`, 504, "GET", "/api/chat/conversations", "limit=20&offset=0", "history_timeout"},
		"core denied":    {401, `{}`, `{"action":"list"}`, 401, "GET", "/api/chat/conversations", "limit=20&offset=0", "session_rejected"},
		"bad page":       {200, `{"conversations":[],"owner":"x"}`, `{"action":"list"}`, 502, "GET", "/api/chat/conversations", "limit=20&offset=0", "invalid_history_response"},
		"too many":       {200, `{"conversations":[` + strings.TrimSuffix(strings.Repeat(`{"id":"`+historyID+`","created_at":`+historyTime+`,"last_turn_at":`+historyTime+`},`, 51), ",") + `]}`, `{"action":"list"}`, 502, "GET", "/api/chat/conversations", "limit=20&offset=0", ""},
		"unsafe block":   {200, `{"turns":[{"seq":1,"question":"Q","answer":"A","created_at":` + historyTime + `,"blocks_version":1,"blocks":[{"type":"download","items":[{"title":"F","url":"https://evil.example/x.gov.lk"}]}]}]}`, `{"action":"turns","conversation_id":"` + historyID + `"}`, 502, "GET", "/api/chat/conversations/" + historyID + "/turns", "limit=20", ""},
	} {
		t.Run(name, func(t *testing.T) {
			server, calls := historyServer(t, tc.status, tc.core)
			w := historyPost(historyRouter(t, server, &chatSessionDouble{}, true), tc.body, nil)
			if w.Code != tc.want || len(*calls) != 1 {
				t.Fatalf("status=%d want=%d calls=%d body=%s", w.Code, tc.want, len(*calls), w.Body)
			}

			call := (*calls)[0]
			if call.method != tc.method || call.path != tc.path || call.query != tc.query || call.auth != "Bearer synthetic-access" {
				t.Fatalf("core got %+v", call)
			}

			if !strings.Contains(w.Body.String(), tc.contains) || strings.Contains(w.Body.String(), "synthetic-access") {
				t.Fatalf("body %s", w.Body)
			}

			if tc.want == 204 && w.Body.Len() != 0 {
				t.Fatalf("delete returned a body")
			}

			if w.Header().Get("Cache-Control") != "no-store" {
				t.Fatal("cache policy missing")
			}
		})
	}
}

func TestWebConversationsRejectsBeforeCore(t *testing.T) {
	for name, tc := range map[string]struct {
		body    string
		edit    func(*http.Request)
		session *chatSessionDouble
		want    int
	}{
		"no cookie":       {`{"action":"list"}`, func(r *http.Request) { r.Header.Del("Cookie") }, nil, 401},
		"no csrf":         {`{"action":"list"}`, func(r *http.Request) { r.Header.Del("X-CSRF-Token") }, nil, 403},
		"wrong csrf":      {`{"action":"list"}`, func(r *http.Request) { r.Header.Set("X-CSRF-Token", strings.Repeat("A", 42)+"E") }, nil, 401},
		"denied session":  {`{"action":"list"}`, nil, &chatSessionDouble{denied: true}, 401},
		"no web header":   {`{"action":"list"}`, func(r *http.Request) { r.Header.Del("X-GovAI-Web") }, nil, 403},
		"wrong origin":    {`{"action":"list"}`, func(r *http.Request) { r.Header.Set("Origin", "https://other.test") }, nil, 403},
		"no tls":          {`{"action":"list"}`, func(r *http.Request) { r.TLS = nil }, nil, 426},
		"bearer header":   {`{"action":"list"}`, func(r *http.Request) { r.Header.Set("Authorization", "Bearer x") }, nil, 403},
		"get":             {``, func(r *http.Request) { r.Method = "GET" }, nil, 405},
		"wrong media":     {`{"action":"list"}`, func(r *http.Request) { r.Header.Set("Content-Type", "text/plain") }, nil, 415},
		"query string":    {`{"action":"list"}`, func(r *http.Request) { r.URL.RawQuery = "owner=x" }, nil, 415},
		"unknown action":  {`{"action":"delete_all"}`, nil, nil, 400},
		"owner field":     {`{"action":"list","owner":"someone"}`, nil, nil, 400},
		"citizen field":   {`{"action":"turns","conversation_id":"` + historyID + `","citizen":"x"}`, nil, nil, 400},
		"field for other": {`{"action":"list","conversation_id":"` + historyID + `"}`, nil, nil, 400},
		"duplicate":       {`{"action":"list","action":"delete"}`, nil, nil, 400},
		"limit too big":   {`{"action":"list","limit":51}`, nil, nil, 400},
		"limit zero":      {`{"action":"list","limit":0}`, nil, nil, 400},
		"limit fraction":  {`{"action":"list","limit":2.5}`, nil, nil, 400},
		"limit string":    {`{"action":"list","limit":"20"}`, nil, nil, 400},
		"offset negative": {`{"action":"list","offset":-1}`, nil, nil, 400},
		"offset too big":  {`{"action":"list","offset":10001}`, nil, nil, 400},
		"before zero":     {`{"action":"turns","conversation_id":"` + historyID + `","before":0}`, nil, nil, 400},
		"missing id":      {`{"action":"delete"}`, nil, nil, 400},
		"uppercase id":    {`{"action":"delete","conversation_id":"` + strings.ToUpper(historyID) + `"}`, nil, nil, 400},
		"path id":         {`{"action":"delete","conversation_id":"../../admin"}`, nil, nil, 400},
		"not an object":   {`["list"]`, nil, nil, 400},
		"trailing json":   {`{"action":"list"}{}`, nil, nil, 400},
		"oversized":       {`{"action":"list","pad":"` + strings.Repeat("x", 2000) + `"}`, nil, nil, 400},
	} {
		t.Run(name, func(t *testing.T) {
			server, calls := historyServer(t, 200, `{"conversations":[]}`)
			session := tc.session
			if session == nil {
				session = &chatSessionDouble{}
			}

			w := historyPost(historyRouter(t, server, session, true), tc.body, tc.edit)
			if w.Code != tc.want || len(*calls) != 0 {
				t.Fatalf("status=%d want=%d calls=%d body=%s", w.Code, tc.want, len(*calls), w.Body)
			}
		})
	}
}

func TestWebConversationsOffWithoutChatGateway(t *testing.T) {
	server, calls := historyServer(t, 200, `{"conversations":[]}`)
	w := historyPost(historyRouter(t, server, &chatSessionDouble{}, false), `{"action":"list"}`, func(r *http.Request) { r.Header.Del("Origin") })
	if w.Code != 404 || len(*calls) != 0 {
		t.Fatalf("status=%d calls=%d", w.Code, len(*calls))
	}
}

func TestWebConversationsPreflight(t *testing.T) {
	server, _ := historyServer(t, 200, `{}`)
	w := historyPost(historyRouter(t, server, &chatSessionDouble{}, true), ``, func(r *http.Request) {
		r.Method = "OPTIONS"
		r.Header.Set("Access-Control-Request-Method", "POST")
		r.Header.Set("Access-Control-Request-Headers", "Content-Type, X-GovAI-Web, X-CSRF-Token")
	})
	if w.Code != 204 || w.Header().Get("Access-Control-Allow-Origin") != "https://govai.test" {
		t.Fatalf("status=%d", w.Code)
	}
}

func TestEnableConversationsRequiresForwarder(t *testing.T) {
	h := browserHandler(t, &browserDouble{})
	if err := h.EnableConversations(nil); !errors.Is(err, chatgateway.ErrUnavailable) {
		t.Fatal("unsafe dependency accepted")
	}
}

func TestWebChatReplyBlocksPassThrough(t *testing.T) {
	reply := `{"answer":"Bring your ID.","blocks_version":1,"blocks":[{"type":"document_checklist","title":"Documents","items":[{"text":"ID","required":true}]}]}`
	server, _ := historyServer(t, 200, reply)
	req := httptest.NewRequest("POST", "https://govai.test/api/v1/web/chat", strings.NewReader(`{"message":"What do I bring?"}`))
	req.RemoteAddr = "127.0.0.1:1234"
	req.Header.Set("Origin", "https://govai.test")
	req.Header.Set("X-GovAI-Web", "1")
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-CSRF-Token", syntheticWebSecret)
	req.AddCookie(&http.Cookie{Name: handler.WebSessionCookie, Value: syntheticWebSecret})
	w := httptest.NewRecorder()
	historyRouter(t, server, &chatSessionDouble{}, true).ServeHTTP(w, req)
	if w.Code != 200 || !strings.Contains(w.Body.String(), `"blocks_version":1,"blocks":[{"type":"document_checklist","title":"Documents","items":[{"text":"ID","required":true}]}]`) {
		t.Fatalf("status=%d body=%s", w.Code, w.Body)
	}
}
