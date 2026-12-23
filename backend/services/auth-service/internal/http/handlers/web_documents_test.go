package handler_test

import (
	"bytes"
	"crypto/x509"
	"errors"
	"io"
	"mime/multipart"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/chatgateway"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/http/handlers"
)

const walletID = "0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f"

type walletCall struct {
	method, path, auth, contentType string
	body                            []byte
}

// walletServer is a fake core: it records each call and answers with the given status, media type, body and headers.
func walletServer(t *testing.T, status int, media, body string, header map[string]string) (*httptest.Server, *[]walletCall) {
	t.Helper()
	calls := &[]walletCall{}
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		data, _ := io.ReadAll(r.Body)
		*calls = append(*calls, walletCall{r.Method, r.URL.Path, r.Header.Get("Authorization"), r.Header.Get("Content-Type"), data})
		if r.Header.Get("Cookie") != "" || r.Header.Get("X-CSRF-Token") != "" {
			t.Error("browser credentials forwarded to core")
		}

		for key, value := range header {
			w.Header().Set(key, value)
		}
		if media != "" {
			w.Header().Set("Content-Type", media)
		}

		w.WriteHeader(status)
		_, _ = io.WriteString(w, body)
	}))
	t.Cleanup(server.Close)
	return server, calls
}

func walletRouter(t *testing.T, server *httptest.Server, enable bool) http.Handler {
	t.Helper()
	roots := x509.NewCertPool()
	roots.AddCert(server.Certificate())
	client, err := chatgateway.New(server.URL+"/api/chat/message", roots, 2*time.Second)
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

	h, err := handler.NewWebSessionHandler(&chatSessionDouble{}, limit, "https://govai.test")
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

		if err := h.EnableDocuments(client); err != nil {
			t.Fatal(err)
		}
	}

	return handler.NewRouter(handler.RouterOptions{WebSessions: h})
}

func walletRequest(method, path, contentType string, body io.Reader, edit func(*http.Request)) *http.Request {
	req := httptest.NewRequest(method, "https://govai.test"+path, body)
	req.RemoteAddr = "127.0.0.1:1234"
	req.Header.Set("Origin", "https://govai.test")
	req.Header.Set("X-GovAI-Web", "1")
	req.Header.Set("X-CSRF-Token", syntheticWebSecret)
	if contentType != "" {
		req.Header.Set("Content-Type", contentType)
	}

	req.AddCookie(&http.Cookie{Name: handler.WebSessionCookie, Value: syntheticWebSecret})
	if edit != nil {
		edit(req)
	}

	return req
}

func walletPost(router http.Handler, body string, edit func(*http.Request)) *httptest.ResponseRecorder {
	w := httptest.NewRecorder()
	router.ServeHTTP(w, walletRequest("POST", "/api/v1/web/documents", "application/json", strings.NewReader(body), edit))
	return w
}

func multipartBody(t *testing.T) ([]byte, string) {
	t.Helper()
	var buf bytes.Buffer
	writer := multipart.NewWriter(&buf)
	for name, value := range map[string]string{"document_type": "nic", "consent": "v1", "execute": "false", "front": "SYNTHETIC-IMAGE"} {
		if err := writer.WriteField(name, value); err != nil {
			t.Fatal(err)
		}
	}

	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}

	return buf.Bytes(), writer.FormDataContentType()
}

func TestWebDocumentsActions(t *testing.T) {
	list := `{"items":[{"extraction_id":"` + walletID + `","status":"stored"}],"consent_version":"v1"}`
	for name, tc := range map[string]struct {
		status       int
		media        string
		core         string
		body         string
		want         int
		method, path string
		wantMedia    string
		contains     string
	}{
		"list":     {200, "application/json", list, `{"action":"list"}`, 200, "GET", "/api/v1/documents/extractions", "application/json", list},
		"get":      {200, "application/json", `{"status":"completed"}`, `{"action":"get","extraction_id":"` + walletID + `"}`, 200, "GET", "/api/v1/documents/extractions/" + walletID, "application/json", `"completed"`},
		"image":    {200, "image/jpeg", "JPEG-BYTES", `{"action":"image","extraction_id":"` + walletID + `","side":"back"}`, 200, "GET", "/api/v1/documents/extractions/" + walletID + "/images/back", "image/jpeg", "JPEG-BYTES"},
		"execute":  {202, "application/json", `{"extraction_id":"` + walletID + `","status":"pending"}`, `{"action":"execute","extraction_id":"` + walletID + `"}`, 202, "POST", "/api/v1/documents/extractions/" + walletID + "/execute", "application/json", `"pending"`},
		"discard":  {204, "", ``, `{"action":"discard","extraction_id":"` + walletID + `"}`, 204, "POST", "/api/v1/documents/extractions/" + walletID + "/discard", "", ""},
		"open":     {409, "application/json", `{"error":"x","code":"extraction_open"}`, `{"action":"execute","extraction_id":"` + walletID + `"}`, 409, "POST", "/api/v1/documents/extractions/" + walletID + "/execute", "application/json", "extraction_open"},
		"invalid":  {422, "application/json", `{"error":"x","code":"field_invalid","fields":["full_name"]}`, `{"action":"get","extraction_id":"` + walletID + `"}`, 422, "GET", "/api/v1/documents/extractions/" + walletID, "application/json", `"fields":["full_name"]`},
		"off":      {404, "application/json", `{"error":"x","code":"route_not_found"}`, `{"action":"list"}`, 404, "GET", "/api/v1/documents/extractions", "application/json", "documents_unavailable"},
		"timeout":  {504, "application/json", `{}`, `{"action":"list"}`, 504, "GET", "/api/v1/documents/extractions", "application/json", "documents_timeout"},
		"denied":   {401, "application/json", `{}`, `{"action":"list"}`, 401, "GET", "/api/v1/documents/extractions", "application/json", "session_rejected"},
		"bad":      {200, "text/html", `<html>`, `{"action":"list"}`, 502, "GET", "/api/v1/documents/extractions", "application/json", "invalid_documents_response"},
		"down":     {500, "application/json", `{}`, `{"action":"list"}`, 503, "GET", "/api/v1/documents/extractions", "application/json", "documents_unavailable"},
		"draft":    {200, "application/json", `{"status":"ready_for_review"}`, `{"action":"draft","draft_id":"` + walletID + `"}`, 200, "GET", "/api/v1/drafts/" + walletID, "application/json", `"ready_for_review"`},
		"drafts":   {200, "application/json", `{"drafts":[]}`, `{"action":"drafts"}`, 200, "GET", "/api/v1/drafts", "application/json", `"drafts"`},
		"no draft": {404, "application/json", `{"error":"x","code":"draft_not_found"}`, `{"action":"draft","draft_id":"` + walletID + `"}`, 404, "GET", "/api/v1/drafts/" + walletID, "application/json", "draft_not_found"},
	} {
		t.Run(name, func(t *testing.T) {
			server, calls := walletServer(t, tc.status, tc.media, tc.core, nil)
			w := walletPost(walletRouter(t, server, true), tc.body, nil)
			if w.Code != tc.want || len(*calls) != 1 {
				t.Fatalf("status=%d want=%d calls=%d body=%s", w.Code, tc.want, len(*calls), w.Body)
			}

			call := (*calls)[0]
			if call.method != tc.method || call.path != tc.path || call.auth != "Bearer synthetic-access" {
				t.Fatalf("core got %+v", call)
			}

			if !strings.Contains(w.Body.String(), tc.contains) || strings.Contains(w.Body.String(), "synthetic-access") {
				t.Fatalf("body %s", w.Body)
			}

			if tc.wantMedia != "" && !strings.HasPrefix(w.Header().Get("Content-Type"), tc.wantMedia) {
				t.Fatalf("content type %q", w.Header().Get("Content-Type"))
			}

			if tc.want == 204 && w.Body.Len() != 0 {
				t.Fatal("discard returned a body")
			}

			if name == "image" && w.Header().Get("Content-Disposition") != "inline" {
				t.Fatal("image is not inline")
			}

			if w.Header().Get("Cache-Control") != "no-store" {
				t.Fatal("cache policy missing")
			}
		})
	}
}

func TestWebDocumentsConfirmIsReEncoded(t *testing.T) {
	server, calls := walletServer(t, 200, "application/json", `{"profile_revision":3,"saved_fields":["full_name"]}`, nil)
	body := `{"action":"confirm","extraction_id":"` + walletID + `","profile_revision":2,"decisions":{` +
		`"full_name":{"action":"accept","value":"ignored"},"gender":{"action":"edit","value":"female"},"nic_number":{"action":"keep"}}}`

	w := walletPost(walletRouter(t, server, true), body, nil)
	if w.Code != 200 || len(*calls) != 1 {
		t.Fatalf("status=%d calls=%d body=%s", w.Code, len(*calls), w.Body)
	}

	want := `{"profile_revision":2,"decisions":{"full_name":{"action":"accept"},"gender":{"action":"edit","value":"female"},"nic_number":{"action":"keep"}}}`
	call := (*calls)[0]
	if string(call.body) != want || call.contentType != "application/json" || call.path != "/api/v1/documents/extractions/"+walletID+"/confirm" {
		t.Fatalf("core got %s %s %s", call.path, call.contentType, call.body)
	}
}

func TestWebDocumentsRejectsBeforeCore(t *testing.T) {
	id := `"extraction_id":"` + walletID + `"`
	decisions := make([]string, 21)
	for i := range decisions {
		decisions[i] = `"field_` + string(rune('a'+i)) + `":{"action":"keep"}`
	}

	for name, tc := range map[string]struct {
		body string
		edit func(*http.Request)
		want int
	}{
		"no cookie":         {`{"action":"list"}`, func(r *http.Request) { r.Header.Del("Cookie") }, 401},
		"no csrf":           {`{"action":"list"}`, func(r *http.Request) { r.Header.Del("X-CSRF-Token") }, 403},
		"wrong media":       {`{"action":"list"}`, func(r *http.Request) { r.Header.Set("Content-Type", "text/plain") }, 415},
		"query string":      {`{"action":"list"}`, func(r *http.Request) { r.URL.RawQuery = "owner=x" }, 415},
		"get":               {``, func(r *http.Request) { r.Method = "GET" }, 405},
		"unknown action":    {`{"action":"purge"}`, nil, 400},
		"unknown key":       {`{"action":"list","owner":"x"}`, nil, 400},
		"wrong case key":    {`{"action":"get","Extraction_ID":"` + walletID + `"}`, nil, 400},
		"duplicate key":     {`{"action":"list","action":"get"}`, nil, 400},
		"key for other":     {`{"action":"list",` + id + `}`, nil, 400},
		"missing id":        {`{"action":"get"}`, nil, 400},
		"bad uuid":          {`{"action":"get","extraction_id":"../../admin"}`, nil, 400},
		"uppercase uuid":    {`{"action":"get","extraction_id":"` + strings.ToUpper(walletID) + `"}`, nil, 400},
		"bad side":          {`{"action":"image",` + id + `,"side":"left"}`, nil, 400},
		"missing side":      {`{"action":"image",` + id + `}`, nil, 400},
		"trailing json":     {`{"action":"list"}{}`, nil, 400},
		"not an object":     {`["list"]`, nil, 400},
		"oversized":         {`{"action":"list","pad":"` + strings.Repeat("x", 17000) + `"}`, nil, 400},
		"revision missing":  {`{"action":"confirm",` + id + `,"decisions":{}}`, nil, 400},
		"revision string":   {`{"action":"confirm",` + id + `,"profile_revision":"2","decisions":{}}`, nil, 400},
		"revision leading":  {`{"action":"confirm",` + id + `,"profile_revision":02,"decisions":{}}`, nil, 400},
		"revision negative": {`{"action":"confirm",` + id + `,"profile_revision":-1,"decisions":{}}`, nil, 400},
		"decisions array":   {`{"action":"confirm",` + id + `,"profile_revision":1,"decisions":[]}`, nil, 400},
		"too many":          {`{"action":"confirm",` + id + `,"profile_revision":1,"decisions":{` + strings.Join(decisions, ",") + `}}`, nil, 400},
		"bad decision key":  {`{"action":"confirm",` + id + `,"profile_revision":1,"decisions":{"Full Name":{"action":"keep"}}}`, nil, 400},
		"bad decision":      {`{"action":"confirm",` + id + `,"profile_revision":1,"decisions":{"gender":{"action":"delete"}}}`, nil, 400},
		"decision extra":    {`{"action":"confirm",` + id + `,"profile_revision":1,"decisions":{"gender":{"action":"keep","owner":"x"}}}`, nil, 400},
		"decision no act":   {`{"action":"confirm",` + id + `,"profile_revision":1,"decisions":{"gender":{}}}`, nil, 400},
		"long value":        {`{"action":"confirm",` + id + `,"profile_revision":1,"decisions":{"gender":{"action":"edit","value":"` + strings.Repeat("x", 301) + `"}}}`, nil, 400},
		"value not string":  {`{"action":"confirm",` + id + `,"profile_revision":1,"decisions":{"gender":{"action":"edit","value":5}}}`, nil, 400},
		"draft no id":       {`{"action":"draft"}`, nil, 400},
		"drafts with id":    {`{"action":"drafts","draft_id":"` + walletID + `"}`, nil, 400},
		"draft bad id":      {`{"action":"draft","draft_id":"../../profile"}`, nil, 400},
		"draft wrong key":   {`{"action":"draft",` + id + `}`, nil, 400},
	} {
		t.Run(name, func(t *testing.T) {
			server, calls := walletServer(t, 200, "application/json", `{}`, nil)
			w := walletPost(walletRouter(t, server, true), tc.body, tc.edit)
			if w.Code != tc.want || len(*calls) != 0 {
				t.Fatalf("status=%d want=%d calls=%d body=%s", w.Code, tc.want, len(*calls), w.Body)
			}

			if tc.want == 400 && !strings.Contains(w.Body.String(), "invalid_document_request") {
				t.Fatalf("body %s", w.Body)
			}
		})
	}
}

func TestWebDocumentsEditKeepsAnEmptyValue(t *testing.T) {
	server, calls := walletServer(t, 200, "application/json", `{"profile_revision":1,"saved_fields":[]}`, nil)
	body := `{"action":"confirm","extraction_id":"` + walletID + `","profile_revision":0,"decisions":{"gender":{"action":"edit","value":""}}}`

	if w := walletPost(walletRouter(t, server, true), body, nil); w.Code != 200 || len(*calls) != 1 ||
		!strings.Contains(string((*calls)[0].body), `"value":""`) {
		t.Fatalf("status=%d calls=%d", w.Code, len(*calls))
	}
}

func TestWebDocumentsUpload(t *testing.T) {
	body, contentType := multipartBody(t)
	upload := func(router http.Handler, edit func(*http.Request)) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		router.ServeHTTP(w, walletRequest("POST", "/api/v1/web/documents/upload", contentType, bytes.NewReader(body), edit))
		return w
	}

	t.Run("accepted", func(t *testing.T) {
		core := `{"extraction_id":"` + walletID + `","status":"stored"}`
		server, calls := walletServer(t, 202, "application/json", core, nil)

		w := upload(walletRouter(t, server, true), nil)
		if w.Code != 202 || w.Body.String() != core || len(*calls) != 1 {
			t.Fatalf("status=%d calls=%d body=%s", w.Code, len(*calls), w.Body)
		}

		call := (*calls)[0]
		if call.path != "/api/v1/documents/extractions" || call.contentType != contentType || !bytes.Equal(call.body, body) || call.auth != "Bearer synthetic-access" {
			t.Fatalf("core got %+v", call)
		}
	})

	t.Run("core error passes through", func(t *testing.T) {
		core := `{"error":"x","code":"upload_busy"}`
		server, _ := walletServer(t, 503, "application/json", core, map[string]string{"Retry-After": "2"})

		w := upload(walletRouter(t, server, true), nil)
		if w.Code != 503 || w.Body.String() != core || w.Header().Get("Retry-After") != "2" {
			t.Fatalf("status=%d body=%s", w.Code, w.Body)
		}
	})

	for name, tc := range map[string]struct {
		edit func(*http.Request)
		want int
		code string
	}{
		"not multipart": {func(r *http.Request) { r.Header.Set("Content-Type", "application/json") }, 415, "unsupported_media_type"},
		"no boundary":   {func(r *http.Request) { r.Header.Set("Content-Type", "multipart/form-data") }, 415, "unsupported_media_type"},
		"query string":  {func(r *http.Request) { r.URL.RawQuery = "x=1" }, 415, "unsupported_media_type"},
		"no length":     {func(r *http.Request) { r.ContentLength = -1 }, 411, "length_required"},
		"too large":     {func(r *http.Request) { r.ContentLength = chatgateway.MaxDocumentUpload + 1 }, 413, "request_too_large"},
		"no csrf":       {func(r *http.Request) { r.Header.Del("X-CSRF-Token") }, 403, "csrf_required"},
		"no cookie":     {func(r *http.Request) { r.Header.Del("Cookie") }, 401, "session_rejected"},
	} {
		t.Run(name, func(t *testing.T) {
			server, calls := walletServer(t, 202, "application/json", `{}`, nil)
			w := upload(walletRouter(t, server, true), tc.edit)
			if w.Code != tc.want || len(*calls) != 0 || !strings.Contains(w.Body.String(), tc.code) {
				t.Fatalf("status=%d calls=%d body=%s", w.Code, len(*calls), w.Body)
			}
		})
	}
}

func TestWebDocumentsUploadBodyOverTheCapIs413(t *testing.T) {
	server, _ := walletServer(t, 202, "application/json", `{}`, nil)
	body := io.LimitReader(zeros{}, chatgateway.MaxDocumentUpload+10)
	req := walletRequest("POST", "/api/v1/web/documents/upload", "multipart/form-data; boundary=b", body, func(r *http.Request) {
		r.ContentLength = 1 << 20
	})

	w := httptest.NewRecorder()
	walletRouter(t, server, true).ServeHTTP(w, req)
	if w.Code != 413 || !strings.Contains(w.Body.String(), "request_too_large") {
		t.Fatalf("status=%d body=%s", w.Code, w.Body)
	}
}

type zeros struct{}

func (zeros) Read(p []byte) (int, error) { return len(p), nil }

func TestWebDocumentsOffWithoutChatGateway(t *testing.T) {
	server, calls := walletServer(t, 200, "application/json", `{}`, nil)
	router := walletRouter(t, server, false)

	for _, path := range []string{"/api/v1/web/documents", "/api/v1/web/documents/upload"} {
		w := httptest.NewRecorder()
		router.ServeHTTP(w, walletRequest("POST", path, "application/json", strings.NewReader(`{"action":"list"}`), func(r *http.Request) { r.Header.Del("Origin") }))
		if w.Code != 404 || len(*calls) != 0 {
			t.Fatalf("%s: status=%d calls=%d", path, w.Code, len(*calls))
		}
	}
}

func TestWebDocumentsPreflight(t *testing.T) {
	server, _ := walletServer(t, 200, "application/json", `{}`, nil)
	router := walletRouter(t, server, true)

	for _, path := range []string{"/api/v1/web/documents", "/api/v1/web/documents/upload"} {
		w := httptest.NewRecorder()
		router.ServeHTTP(w, walletRequest("OPTIONS", path, "", nil, func(r *http.Request) {
			r.Header.Set("Access-Control-Request-Method", "POST")
			r.Header.Set("Access-Control-Request-Headers", "X-GovAI-Web, X-CSRF-Token")
		}))
		if w.Code != 204 || w.Header().Get("Access-Control-Allow-Origin") != "https://govai.test" {
			t.Fatalf("%s: status=%d", path, w.Code)
		}
	}
}

func TestEnableDocumentsRequiresForwarder(t *testing.T) {
	h := browserHandler(t, &browserDouble{})
	if err := h.EnableDocuments(nil); !errors.Is(err, chatgateway.ErrUnavailable) {
		t.Fatal("unsafe dependency accepted")
	}
}
