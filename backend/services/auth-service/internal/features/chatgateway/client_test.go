package chatgateway

import (
	"context"
	"crypto/x509"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestClientBoundaries(t *testing.T) {
	for _, mode := range []string{
		"ok",
		"redirect",
		"denied",
		"failure",
		"oversized",
		"malformed",
		"media",
		"canceled",
		"untrusted",
	} {
		t.Run(mode, func(t *testing.T) {
			calls := 0
			server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				calls++
				if r.URL.Path != "/api/chat/message" ||
					r.Method != "POST" ||
					r.Header.Get("Authorization") != "Bearer synthetic-access" ||
					r.Header.Get("Cookie") != "" {
					t.Error("invalid upstream boundary")
				}

				switch mode {
				case "redirect":
					w.Header().Set("Location", "/elsewhere")
					w.WriteHeader(302)
					return
				case "denied":
					w.WriteHeader(401)
					return
				case "failure":
					w.WriteHeader(503)
					return
				case "media":
					w.Header().Set("Content-Type", "text/html")
				default:
					w.Header().Set("Content-Type", "application/json")
				}

				if mode == "oversized" {
					fmt.Fprint(w, strings.Repeat("x", (64<<10)+1))
					return
				}

				if mode == "malformed" {
					fmt.Fprint(w, "private invalid body")
					return
				}

				fmt.Fprint(w, `{"answer":"Synthetic","sources":[]}`)
			}))
			defer server.Close()
			roots := x509.NewCertPool()
			if mode != "untrusted" {
				roots.AddCert(server.Certificate())
			}

			client, err := New(server.URL+"/api/chat/message", roots, time.Second)
			if err != nil {
				t.Fatal(err)
			}

			defer client.Close()
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			if mode == "canceled" {
				cancel()
			}

			result, err := client.Ask(ctx, "synthetic-access", []byte(`{"message":"Synthetic question"}`))
			if mode == "ok" {
				if err != nil || len(result.Bytes()) == 0 {
					t.Fatal("success failed")
				}

				if fmt.Sprint(result) != "[REDACTED]" {
					t.Fatal("payload exposed")
				}

				return
			}

			if err == nil {
				t.Fatal("unsafe response accepted")
			}

			if mode == "redirect" && calls != 1 {
				t.Fatal("redirect followed")
			}

			if mode == "denied" && !errors.Is(err, ErrDenied) {
				t.Fatal("wrong classification")
			}
		})
	}
}

func TestUnsafeEndpoints(t *testing.T) {
	for _, u := range []string{
		"http://localhost:5002/api/chat/message",
		"https://user:password@localhost/api/chat/message",
		"https://localhost/api/chat/message?target=other",
		"https://localhost/other",
	} {
		if _, err := New(u, nil, time.Second); err == nil {
			t.Fatal("unsafe endpoint accepted")
		}
	}
}

func TestConversationNotFoundIsClassified(t *testing.T) {
	for _, tc := range []struct {
		name, body string
		want       error
	}{
		{"core conversation_not_found", `{"error":"Conversation not found.","code":"conversation_not_found"}`, ErrConversationNotFound},
		{"other 404", `{"error":"Route not found.","code":"route_not_found"}`, ErrUnavailable},
		{"404 without json", "private not found page", ErrUnavailable},
		{"oversized 404", `{"code":"conversation_not_found","pad":"` + strings.Repeat("x", 2048) + `"}`, ErrUnavailable},
	} {
		t.Run(tc.name, func(t *testing.T) {
			server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				w.Header().Set("Content-Type", "application/json")
				w.WriteHeader(404)
				fmt.Fprint(w, tc.body)
			}))
			defer server.Close()
			roots := x509.NewCertPool()
			roots.AddCert(server.Certificate())
			client, err := New(server.URL+"/api/chat/message", roots, time.Second)
			if err != nil {
				t.Fatal(err)
			}

			defer client.Close()
			_, err = client.Ask(context.Background(), "synthetic-access", []byte(`{"message":"Synthetic question"}`))
			if !errors.Is(err, tc.want) {
				t.Fatalf("got %v, want %v", err, tc.want)
			}
		})
	}
}

func TestAnswerPendingAndRequestIDAreForwarded(t *testing.T) {
	for _, tc := range []struct {
		name, body string
		want       error
	}{
		{"core answer_pending", `{"error":"Still answering.","code":"answer_pending"}`, ErrAnswerPending},
		{"other 503", `{"error":"Busy.","code":"chat_busy"}`, ErrUnavailable},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var requestID string
			server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				requestID = r.Header.Get("X-Request-ID")
				w.Header().Set("Content-Type", "application/json")
				w.WriteHeader(503)
				fmt.Fprint(w, tc.body)
			}))
			defer server.Close()
			roots := x509.NewCertPool()
			roots.AddCert(server.Certificate())
			client, err := New(server.URL+"/api/chat/message", roots, time.Second)
			if err != nil {
				t.Fatal(err)
			}

			defer client.Close()
			ctx := WithRequestID(context.Background(), "0123456789abcdef0123456789abcdef")
			_, err = client.Ask(ctx, "synthetic-access", []byte(`{"message":"Synthetic question"}`))
			if !errors.Is(err, tc.want) || requestID != "0123456789abcdef0123456789abcdef" {
				t.Fatalf("got %v and request ID %q", err, requestID)
			}
		})
	}
}

// newTestClient is a client that trusts the test server, with the given timeout.
func newTestClient(t *testing.T, server *httptest.Server, timeout time.Duration) *Client {
	t.Helper()
	roots := x509.NewCertPool()
	roots.AddCert(server.Certificate())
	client, err := New(server.URL+"/api/chat/message", roots, timeout)
	if err != nil {
		t.Fatal(err)
	}

	t.Cleanup(client.Close)
	return client
}

func TestTimeoutIsNotRetried(t *testing.T) {
	for _, mode := range []string{"slow core", "core 504"} {
		t.Run(mode, func(t *testing.T) {
			var calls atomic.Int32
			server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				calls.Add(1)
				if mode == "core 504" {
					w.Header().Set("Content-Type", "application/json")
					w.WriteHeader(504)
					fmt.Fprint(w, `{"error":"Chat request timed out.","code":"chat_timeout"}`)
					return
				}

				// The server notices the client leave only after the body is read
				_, _ = io.Copy(io.Discard, r.Body)
				<-r.Context().Done()
			}))
			defer server.Close()
			client := newTestClient(t, server, time.Second)

			_, err := client.Ask(context.Background(), "synthetic-access", []byte(`{"message":"Synthetic question"}`))
			if !errors.Is(err, ErrTimeout) {
				t.Fatalf("got %v, want a timeout", err)
			}

			// The app resends the same message_id itself; the gateway never asks twice
			time.Sleep(100 * time.Millisecond)
			if calls.Load() != 1 {
				t.Fatalf("core asked %d times", calls.Load())
			}
		})
	}
}

func TestCancelledAskIsNotRetried(t *testing.T) {
	var calls atomic.Int32
	arrived := make(chan struct{}, 1)
	gone := make(chan struct{}, 1)
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		_, _ = io.Copy(io.Discard, r.Body)
		arrived <- struct{}{}
		<-r.Context().Done()
		gone <- struct{}{}
	}))
	defer server.Close()
	client := newTestClient(t, server, 5*time.Second)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go func() {
		<-arrived
		cancel()
	}()

	// The browser left: the call to core ends, and the gateway does not ask again
	if _, err := client.Ask(ctx, "synthetic-access", []byte(`{"message":"Synthetic question"}`)); err == nil || errors.Is(err, ErrTimeout) {
		t.Fatalf("got %v, want a cancelled ask", err)
	}

	select {
	case <-gone:
	case <-time.After(5 * time.Second):
		t.Fatal("core request not cancelled")
	}

	if calls.Load() != 1 {
		t.Fatalf("core asked %d times", calls.Load())
	}
}
