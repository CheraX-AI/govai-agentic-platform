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

const detailsToken = "synthetic-details-token-0123456789abcdef"

func detailsHandler(t *testing.T, lookup CitizenDetailsLookup) http.Handler {
	t.Helper()

	h, err := NewCitizenDetailsHandler(detailsToken, lookup)
	if err != nil {
		t.Fatal(err)
	}

	return h
}

func detailsRequestFor(body string, edit func(*http.Request)) *http.Request {
	r := httptest.NewRequest(http.MethodPost, "/internal/v1/citizen-details", strings.NewReader(body))
	r.TLS = &tls.ConnectionState{}
	r.Header.Set("Authorization", "Bearer "+detailsToken)
	r.Header.Set("Content-Type", "application/json")
	if edit != nil {
		edit(r)
	}

	return r
}

func TestCitizenDetailsReturnsTheFields(t *testing.T) {
	var seen []string
	h := detailsHandler(t, func(_ context.Context, issuer, subject string) (map[string]string, error) {
		seen = []string{issuer, subject}
		return map[string]string{"address_line_1": "No 1, Sample Road", "district": "Testville", "mobile_number": "0771234567"}, nil
	})

	w := httptest.NewRecorder()
	h.ServeHTTP(w, detailsRequestFor(`{"issuer":"https://issuer.test/realms/GovAI","subject":"citizen-a"}`, nil))

	if w.Code != 200 || !strings.Contains(w.Body.String(), `"district":"Testville"`) || w.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("%d %s", w.Code, w.Body)
	}

	if seen[0] != "https://issuer.test/realms/GovAI" || seen[1] != "citizen-a" {
		t.Fatalf("lookup got %v", seen)
	}
}

func TestCitizenDetailsRefusesBeforeTheLookup(t *testing.T) {
	called := false
	h := detailsHandler(t, func(context.Context, string, string) (map[string]string, error) {
		called = true
		return nil, nil
	})
	body := `{"issuer":"https://issuer.test/realms/GovAI","subject":"citizen-a"}`

	for name, tc := range map[string]struct {
		body string
		edit func(*http.Request)
		want int
	}{
		"no token":      {body, func(r *http.Request) { r.Header.Del("Authorization") }, 401},
		"wrong token":   {body, func(r *http.Request) { r.Header.Set("Authorization", "Bearer wrong-token-wrong-token-wrong-token") }, 401},
		"two tokens":    {body, func(r *http.Request) { r.Header.Add("Authorization", "Bearer "+detailsToken) }, 401},
		"browser":       {body, func(r *http.Request) { r.Header.Set("Origin", "https://localhost:5173") }, 401},
		"plain http":    {body, func(r *http.Request) { r.TLS = nil }, 401},
		"get":           {body, func(r *http.Request) { r.Method = http.MethodGet }, 405},
		"wrong media":   {body, func(r *http.Request) { r.Header.Set("Content-Type", "text/plain") }, 400},
		"query":         {body, func(r *http.Request) { r.URL.RawQuery = "subject=x" }, 400},
		"unknown key":   {`{"issuer":"i","subject":"s","value":"x"}`, nil, 400},
		"missing owner": {`{"issuer":"i"}`, nil, 400},
		"trailing":      {body + `{}`, nil, 400},
	} {
		t.Run(name, func(t *testing.T) {
			w := httptest.NewRecorder()
			h.ServeHTTP(w, detailsRequestFor(tc.body, tc.edit))
			if w.Code != tc.want || called {
				t.Fatalf("status %d want %d called %v", w.Code, tc.want, called)
			}
		})
	}
}

func TestCitizenDetailsNotFoundAndFailure(t *testing.T) {
	body := `{"issuer":"https://issuer.test/realms/GovAI","subject":"citizen-a"}`

	missing := detailsHandler(t, func(context.Context, string, string) (map[string]string, error) { return nil, ErrDetailsNotFound })
	w := httptest.NewRecorder()
	missing.ServeHTTP(w, detailsRequestFor(body, nil))
	if w.Code != 404 {
		t.Fatalf("not found: %d", w.Code)
	}

	broken := detailsHandler(t, func(context.Context, string, string) (map[string]string, error) { return nil, errors.New("down") })
	w = httptest.NewRecorder()
	broken.ServeHTTP(w, detailsRequestFor(body, nil))
	if w.Code != 503 || strings.Contains(w.Body.String(), "down") {
		t.Fatalf("failure: %d %s", w.Code, w.Body)
	}
}

func TestCitizenDetailsNeedsATokenAndLookup(t *testing.T) {
	if _, err := NewCitizenDetailsHandler("short", func(context.Context, string, string) (map[string]string, error) { return nil, nil }); err == nil {
		t.Fatal("short token accepted")
	}

	if _, err := NewCitizenDetailsHandler(detailsToken, nil); err == nil {
		t.Fatal("missing lookup accepted")
	}
}
