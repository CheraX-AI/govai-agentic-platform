package handler_test

import (
	"crypto/x509"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	handler "github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/http/handlers"
)

func TestWebNotificationsGateway(t *testing.T) {
	for _, mode := range []string{
		"list", "unread", "read", "preferences", "save", "missing csrf", "wrong csrf",
		"missing cookie", "wrong origin", "denied", "duplicate", "unknown", "wrong id",
		"bad reply", "private reply", "redirect", "upstream denied", "upstream failed",
		"preflight", "disabled", "no tls",
	} {
		t.Run(mode, func(t *testing.T) {
			calls := 0
			upstream := httptest.NewTLSServer(http.HandlerFunc(
				func(w http.ResponseWriter, r *http.Request) {
					calls++
					if r.Header.Get("Authorization") != "Bearer synthetic-access" ||
						r.Header.Get("Cookie") != "" || r.Header.Get("X-CSRF-Token") != "" {
						t.Error("browser credentials crossed upstream boundary")
					}
					w.Header().Set("Content-Type", "application/json")
					switch mode {
					case "redirect":
						w.Header().Set("Location", "/private")
						w.WriteHeader(302)
					case "upstream denied":
						w.WriteHeader(401)
					case "upstream failed":
						w.WriteHeader(500)
						io.WriteString(w, "private detail")
					case "bad reply":
						io.WriteString(w, `{"items":null,"next_cursor":null}`)
					case "private reply":
						io.WriteString(w, `{"items":[],"next_cursor":null,"secret":"private"}`)
					case "read":
						if r.Method != "PATCH" || !strings.HasSuffix(r.URL.Path, "/read") {
							t.Error("mark-read was not forwarded correctly")
						}
						w.WriteHeader(204)
					case "unread":
						io.WriteString(w, `{"unread_count":2}`)
					case "preferences", "save":
						if mode == "save" {
							b, _ := io.ReadAll(r.Body)
							if r.Method != "PUT" || string(b) !=
								`{"email_enabled":true,"in_app_enabled":false}` {
								t.Error("preferences request changed")
							}
						}
						io.WriteString(w, `{"email_enabled":true,"in_app_enabled":false,`+
							`"locale":"en","security_in_app_required":true}`)
					default:
						if r.Method != "GET" || r.URL.Path != "/api/notifications" ||
							r.URL.Query().Get("limit") != "20" {
							t.Error("list request changed")
						}
						io.WriteString(w, `{"items":[],"next_cursor":null}`)
					}
				}))
			defer upstream.Close()
			roots := x509.NewCertPool()
			roots.AddCert(upstream.Certificate())
			client, err := handler.NewNotificationClient(upstream.URL+"/api/notifications", roots)
			if err != nil {
				t.Fatal(err)
			}
			defer client.Close()
			service := &chatSessionDouble{denied: mode == "denied"}
			var h *handler.WebSessionHandler

			// Use the forwarding-capable service, retaining the real cookie/origin policy.

			limiter, err := handler.NewLocalRegistrationLimiter(handler.RegistrationLimitConfig{
				Key: []byte(strings.Repeat("r", 32)), IPAttempts: 100, EmailAttempts: 100,
				MaxKeys: 1024, MaxConcurrent: 8,
				IPWindow: 60000000000, EmailWindow: 60000000000,
			})
			if err != nil {
				t.Fatal(err)
			}
			h, err = handler.NewWebSessionHandler(service, limiter, "https://govai.test")
			if err != nil {
				t.Fatal(err)
			}
			if mode != "disabled" {
				if err := h.EnableNotifications(client); err != nil {
					t.Fatal(err)
				}
			}
			body := `{"action":"list"}`
			switch mode {
			case "unread":
				body = `{"action":"unread"}`
			case "read":
				body = `{"action":"read","id":"00000000-0000-4000-8000-000000000001"}`
			case "preferences":
				body = `{"action":"preferences"}`
			case "save":
				body = `{"action":"save_preferences","email_enabled":true,"in_app_enabled":false}`
			case "duplicate":
				body = `{"action":"list","action":"unread"}`
			case "unknown":
				body = `{"action":"list","subject":"someone_else"}`
			case "wrong id":
				body = `{"action":"read","id":"../other"}`
			}
			req := httptest.NewRequest("POST", "https://govai.test/api/v1/web/notifications",
				strings.NewReader(body))
			req.RemoteAddr = "127.0.0.1:4321"
			req.Header.Set("Origin", "https://govai.test")
			req.Header.Set("X-GovAI-Web", "1")
			req.Header.Set("X-CSRF-Token", syntheticWebSecret)
			req.Header.Set("Content-Type", "application/json")
			req.AddCookie(&http.Cookie{Name: handler.WebSessionCookie, Value: syntheticWebSecret})
			switch mode {
			case "missing csrf":
				req.Header.Del("X-CSRF-Token")
			case "wrong csrf":
				req.Header.Set("X-CSRF-Token", strings.Repeat("B", 42)+"A")
			case "missing cookie":
				req.Header.Del("Cookie")
			case "wrong origin":
				req.Header.Set("Origin", "https://other.test")
			case "no tls":
				req.TLS = nil
			case "preflight":
				req.Method = "OPTIONS"
				req.Header.Set("Access-Control-Request-Method", "POST")
				req.Header.Set("Access-Control-Request-Headers", "Content-Type,X-CSRF-Token,X-GovAI-Web")
			}
			w := httptest.NewRecorder()
			handler.NewRouter(handler.RouterOptions{WebSessions: h}).ServeHTTP(w, req)
			want, wantCalls := 200, 0
			switch mode {
			case "list", "unread", "preferences", "save":
				wantCalls = 1
			case "read":
				want, wantCalls = 204, 1
			case "missing csrf", "wrong origin":
				want = 403
			case "wrong csrf", "missing cookie", "denied":
				want = 401
			case "duplicate", "unknown", "wrong id":
				want = 400
			case "bad reply", "private reply", "redirect", "upstream failed":
				want, wantCalls = 503, 1
			case "upstream denied":
				want, wantCalls = 401, 1
			case "preflight":
				want = 204
			case "disabled":
				want = 403
			case "no tls":
				want = 426
			}
			if w.Code != want || calls != wantCalls || strings.Contains(w.Body.String(), "private") {
				t.Fatalf("status=%d want=%d calls=%d want=%d", w.Code, want, calls, wantCalls)
			}
		})
	}
}
