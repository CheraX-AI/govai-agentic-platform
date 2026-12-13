package agentclient

import (
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

func newClient(t *testing.T, server *httptest.Server, mode string, timeout time.Duration) *Client {
	t.Helper()

	client, err := New(Config{URL: server.URL + "/api/v1/extractions", AuthMode: mode, BearerToken: "synthetic-token", Timeout: timeout}, server.Client())
	if err != nil {
		t.Fatal(err)
	}

	return client
}

func images() []profile.Image {
	return []profile.Image{{Side: "front", JPEG: []byte("JPEG-BYTES-SYNTHETIC")}}
}

func TestRequestShape(t *testing.T) {
	var header http.Header
	var body struct {
		DocumentType string `json:"document_type"`
		Images       []struct {
			Side      string `json:"side"`
			MediaType string `json:"media_type"`
			Data      string `json:"data"`
		} `json:"images"`
	}

	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		header = r.Header.Clone()
		data, _ := io.ReadAll(r.Body)
		_ = json.Unmarshal(data, &body)
		_, _ = w.Write([]byte(`{"version":1}`))
	}))
	defer server.Close()

	out, err := newClient(t, server, "bearer", 10*time.Second).Extract(t.Context(), "req-1", "nic", images())
	if err != nil || string(out) != `{"version":1}` {
		t.Fatalf("Extract() = %q, %v", out, err)
	}

	if header.Get("Authorization") != "Bearer synthetic-token" || header.Get("X-Request-ID") != "req-1" ||
		header.Get("Content-Type") != "application/json" || header.Get("Accept") != "application/json" {
		t.Errorf("headers = %v", header)
	}
	for name := range header {
		if strings.HasPrefix(strings.ToLower(name), "x-govai-citizen") {
			t.Errorf("citizen header %s sent", name)
		}
	}

	decoded, _ := base64.StdEncoding.DecodeString(body.Images[0].Data)
	if body.DocumentType != "nic" || body.Images[0].Side != "front" || body.Images[0].MediaType != "image/jpeg" || string(decoded) != "JPEG-BYTES-SYNTHETIC" {
		t.Errorf("body = %+v", body)
	}
}

func TestNoAuthorizationInNoneMode(t *testing.T) {
	var auth string
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		auth = r.Header.Get("Authorization")
		_, _ = w.Write([]byte("{}"))
	}))
	defer server.Close()

	if _, err := newClient(t, server, "none", 10*time.Second).Extract(t.Context(), "r", "nic", images()); err != nil || auth != "" {
		t.Errorf("err = %v, auth = %q", err, auth)
	}
}

func TestStatusMapping(t *testing.T) {
	cases := []struct {
		status    int
		body      string
		code      string
		retryable bool
	}{
		{400, `{"code":"invalid_request"}`, "invalid_request", false},
		{400, `{"code":"document_type_disabled"}`, "document_type_disabled", false},
		{400, `not json`, "invalid_request", false},
		{401, ``, "agent_auth", false},
		{403, ``, "agent_auth", false},
		{404, ``, "extraction_disabled", false},
		{413, ``, "image_too_large", false},
		{422, ``, "ocr_rejected", false},
		{429, ``, "agent_unavailable", true},
		{502, ``, "agent_unavailable", true},
		{503, ``, "agent_unavailable", true},
		{504, ``, "agent_unavailable", true},
		{500, ``, "agent_error", false},
		{418, ``, "agent_error", false},
	}

	for _, tc := range cases {
		server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			w.WriteHeader(tc.status)
			_, _ = w.Write([]byte(tc.body))
		}))

		_, err := newClient(t, server, "bearer", 10*time.Second).Extract(t.Context(), "r", "nic", images())
		server.Close()

		var failure *profile.ExtractorError
		if !errors.As(err, &failure) || failure.Code != tc.code || failure.Retryable != tc.retryable {
			t.Errorf("status %d: err = %v, want %s retryable=%v", tc.status, err, tc.code, tc.retryable)
		}
	}
}

func TestOversizeResponse(t *testing.T) {
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte(strings.Repeat("x", 256<<10+1)))
	}))
	defer server.Close()

	_, err := newClient(t, server, "bearer", 10*time.Second).Extract(t.Context(), "r", "nic", images())

	var failure *profile.ExtractorError
	if !errors.As(err, &failure) || failure.Code != "invalid_agent_result" {
		t.Errorf("err = %v", err)
	}
}

func TestNetworkErrorAndTimeoutAreRetryable(t *testing.T) {
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		select {
		case <-r.Context().Done():
		case <-time.After(500 * time.Millisecond):
		}
	}))
	client := newClient(t, server, "bearer", 10*time.Second)
	client.http.Timeout = 50 * time.Millisecond

	_, err := client.Extract(t.Context(), "r", "nic", images())
	server.CloseClientConnections()
	server.Close()

	var failure *profile.ExtractorError
	if !errors.As(err, &failure) || failure.Code != "agent_unavailable" || !failure.Retryable {
		t.Errorf("err = %v", err)
	}
}

func TestRedirectIsNotFollowed(t *testing.T) {
	hits := 0
	target := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		hits++
		_, _ = w.Write([]byte("{}"))
	}))
	defer target.Close()

	redirector := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, target.URL, http.StatusTemporaryRedirect)
	}))
	defer redirector.Close()

	_, err := newClient(t, redirector, "bearer", 10*time.Second).Extract(t.Context(), "r", "nic", images())

	var failure *profile.ExtractorError
	if !errors.As(err, &failure) || failure.Code != "agent_error" || failure.Retryable || hits != 0 {
		t.Errorf("err = %v, redirect target hits = %d", err, hits)
	}
}

func TestLargeErrorPageKeepsItsStatusAndReturnsNoData(t *testing.T) {
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(503)
		_, _ = w.Write([]byte(strings.Repeat("<html>", 100<<10)))
	}))
	defer server.Close()

	data, err := newClient(t, server, "bearer", 10*time.Second).Extract(t.Context(), "r", "nic", images())

	var failure *profile.ExtractorError
	if !errors.As(err, &failure) || failure.Code != "agent_unavailable" || !failure.Retryable || data != nil {
		t.Errorf("err = %v, data length = %d", err, len(data))
	}
}

func TestNewRejectsBadSettings(t *testing.T) {
	good := Config{URL: "https://agent.example.test/api/v1/extractions", AuthMode: "bearer", BearerToken: "t", Timeout: 20 * time.Second}

	for name, change := range map[string]func(*Config){
		"http":          func(c *Config) { c.URL = "http://agent.example.test/x" },
		"user info":     func(c *Config) { c.URL = "https://u:p@agent.example.test/x" },
		"query":         func(c *Config) { c.URL = "https://agent.example.test/x?a=b" },
		"no token":      func(c *Config) { c.BearerToken = "" },
		"unknown mode":  func(c *Config) { c.AuthMode = "basic" },
		"short timeout": func(c *Config) { c.Timeout = time.Second },
		"long timeout":  func(c *Config) { c.Timeout = 2 * time.Minute },
	} {
		cfg := good
		change(&cfg)
		if _, err := New(cfg, http.DefaultClient); err == nil {
			t.Errorf("%s accepted", name)
		}
	}

	if _, err := New(good, http.DefaultClient); err != nil {
		t.Errorf("good config refused: %v", err)
	}
}
