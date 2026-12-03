package handler

import (
	"context"
	"crypto/tls"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestNotificationRecipientAuthorization(t *testing.T) {
	const token = "synthetic-service-token-32-characters-long"
	const issuer = "https://identity.test/realms/govai"
	const id = "123e4567-e89b-42d3-a456-426614174000"
	body := `{"event_id":"` + id + `","issuer":"` + issuer + `","subject":"citizen-1"}`
	calls := 0
	lookupErr := error(nil)
	endpoint, err := NewNotificationRecipientHandler(
		token,
		issuer,
		func(_ context.Context, event, iss, sub string) (string, error) {
			calls++
			if event != id || iss != issuer || sub != "citizen-1" {
				t.Fatal("owner binding changed")
			}
			return "synthetic@govai.test", lookupErr
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	for _, scenario := range []struct {
		name, auth, origin, body string
		tls                      bool
		status, calls            int
	}{
		{"no_token", "", "", body, true, 401, 0},
		{"wrong_token", "Bearer wrong", "", body, true, 401, 0},
		{"plaintext", "Bearer " + token, "", body, false, 401, 0},
		{"browser", "Bearer " + token, "https://app.test", body, true, 401, 0},
		{
			"extra_field",
			"Bearer " + token,
			"",
			strings.TrimSuffix(body, "}") + `,"email":"arbitrary@test.test"}`,
			true,
			400,
			0,
		},
		{
			"duplicate_field",
			"Bearer " + token,
			"",
			strings.TrimSuffix(body, "}") + `,"subject":"citizen-1"}`,
			true,
			400,
			0,
		},
		{
			"wrong_issuer",
			"Bearer " + token,
			"",
			strings.ReplaceAll(body, issuer, "https://other.test/realms/govai"),
			true,
			400,
			0,
		},
		{"valid", "Bearer " + token, "", body, true, 200, 1},
	} {
		t.Run(scenario.name, func(t *testing.T) {
			calls = 0
			r := httptest.NewRequest(
				http.MethodPost,
				"https://auth.test/internal/notifications/recipient",
				strings.NewReader(scenario.body),
			)
			r.Header.Set("Content-Type", "application/json")
			if scenario.auth != "" {
				r.Header.Set("Authorization", scenario.auth)
			}
			if scenario.origin != "" {
				r.Header.Set("Origin", scenario.origin)
			}
			if scenario.tls {
				r.TLS = &tls.ConnectionState{}
			} else {
				r.TLS = nil
			}
			w := httptest.NewRecorder()
			endpoint.ServeHTTP(w, r)
			if w.Code != scenario.status || calls != scenario.calls ||
				w.Header().Get("Cache-Control") != "no-store" {
				t.Fatalf("unexpected status/access: %d calls=%d", w.Code, calls)
			}
			if w.Code != 200 && strings.Contains(w.Body.String(), "synthetic@govai.test") {
				t.Fatal("email leaked on rejection")
			}
		})
	}
	for _, failure := range []error{ErrRecipientIneligible, errors.New("provider unavailable")} {
		lookupErr = failure
		r := httptest.NewRequest(
			http.MethodPost,
			"https://auth.test/internal/notifications/recipient",
			strings.NewReader(body),
		)
		r.Header.Set("Authorization", "Bearer "+token)
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		endpoint.ServeHTTP(w, r)
		expected := 503
		if failure == ErrRecipientIneligible {
			expected = 404
		}
		if w.Code != expected || w.Body.Len() != 0 {
			t.Fatal("unsafe recipient failure response")
		}
	}
}

// TestNotificationRecipientEnvelopeLimit includes the maximum allowed subject.

func TestNotificationRecipientEnvelopeLimit(t *testing.T) {
	issuer := "https://identity.test/" + strings.Repeat("a", 1900)
	subject := strings.Repeat("c", 128)
	id := "123e4567-e89b-42d3-a456-426614174000"
	token := "synthetic-service-token-32-characters-long"
	endpoint, err := NewNotificationRecipientHandler(
		token, issuer,
		func(context.Context, string, string, string) (string, error) {
			return "synthetic@govai.test", nil
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	body := `{"event_id":"` + id + `","issuer":"` + issuer +
		`","subject":"` + subject + `"}`
	if len(body) <= 2048 || len(body) > 4096 {
		t.Fatal("invalid envelope boundary fixture")
	}
	request := httptest.NewRequest(
		http.MethodPost, "https://auth.test/internal/notifications/recipient",
		strings.NewReader(body),
	)
	request.Header.Set("Authorization", "Bearer "+token)
	request.Header.Set("Content-Type", "application/json")
	response := httptest.NewRecorder()
	endpoint.ServeHTTP(response, request)
	if response.Code != http.StatusOK {
		t.Fatal("valid issuer and subject were rejected by the envelope limit")
	}
}
