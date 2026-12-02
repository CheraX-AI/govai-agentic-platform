package handler_test

import (
	"bufio"
	"crypto/x509"
	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/chatgateway"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/http/handlers"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestWebChatStreamSecurityAndFlush(t *testing.T) {
	for _, mode := range []string{"success", "interrupted", "no csrf", "wrong origin", "no cookie"} {
		t.Run(mode, func(t *testing.T) {
			release := make(chan struct{})
			defer close(release)
			upstream := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Header.Get("Accept") != chatcontract.StreamMedia || r.Header.Get("Cookie") != "" || r.Header.Get("Authorization") != "Bearer synthetic-access" {
					t.Error("credential/negotiation boundary")
				}
				w.Header().Set("Content-Type", chatcontract.StreamMedia)
				io.WriteString(w, "{\"v\":1,\"type\":\"text\",\"text\":\"Synthetic\"}\n")
				w.(http.Flusher).Flush()
				select {
				case <-release:
				case <-time.After(150 * time.Millisecond):
				}
				if mode == "interrupted" {
					return
				}
				io.WriteString(w, "{\"v\":1,\"type\":\"complete\",\"reply\":{\"answer\":\"Synthetic\",\"sources\":[]}}\n")
			}))
			defer upstream.Close()
			roots := x509.NewCertPool()
			roots.AddCert(upstream.Certificate())
			client, err := chatgateway.New(upstream.URL+"/api/chat/message", roots, time.Second)
			if err != nil {
				t.Fatal(err)
			}
			defer client.Close()
			limit, err := handler.NewLocalRegistrationLimiter(handler.RegistrationLimitConfig{Key: make([]byte, 32), IPAttempts: 60, EmailAttempts: 1, IPWindow: time.Minute, EmailWindow: time.Minute, MaxKeys: 10, MaxConcurrent: 3})
			if err != nil {
				t.Fatal(err)
			}
			h, err := handler.NewWebSessionHandler(&chatSessionDouble{}, limit, "https://govai.test")
			if err != nil {
				t.Fatal(err)
			}
			if err = h.EnableChat(client); err != nil {
				t.Fatal(err)
			}
			router := handler.NewRouter(handler.RouterOptions{WebSessions: h})
			req := httptest.NewRequest("POST", "https://govai.test/api/v1/web/chat", strings.NewReader(`{"message":"Synthetic question"}`))
			req.RemoteAddr = "127.0.0.1:1234"
			req.Header.Set("Origin", "https://govai.test")
			req.Header.Set("X-GovAI-Web", "1")
			req.Header.Set("Content-Type", "application/json")
			req.Header.Set("Accept", chatcontract.StreamMedia)
			if mode != "no csrf" {
				req.Header.Set("X-CSRF-Token", syntheticWebSecret)
			}
			if mode != "no cookie" {
				req.AddCookie(&http.Cookie{Name: "__Host-govai_session", Value: syntheticWebSecret})
			}
			if mode == "wrong origin" {
				req.Header.Set("Origin", "https://attacker.test")
			}
			recorder := httptest.NewRecorder()
			router.ServeHTTP(recorder, req)
			if mode == "no csrf" || mode == "wrong origin" || mode == "no cookie" {
				if recorder.Code == 200 {
					t.Fatal("security bypass")
				}
				return
			}
			if !recorder.Flushed || !strings.HasPrefix(recorder.Header().Get("Content-Type"), chatcontract.StreamMedia) {
				t.Fatalf("no stream: %d %s", recorder.Code, recorder.Body.String())
			}
			reader := bufio.NewReader(strings.NewReader(recorder.Body.String()))
			reply, err := chatcontract.ReadStream(reader, nil)
			if mode == "success" {
				if err != nil || reply.Answer != "Synthetic" {
					t.Fatal(err)
				}
			} else if err == nil || strings.Contains(recorder.Body.String(), `"complete"`) {
				t.Fatal("interrupted stream became success")
			}
		})
	}
}
