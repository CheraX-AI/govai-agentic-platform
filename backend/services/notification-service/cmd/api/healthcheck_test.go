package main

import (
	"encoding/pem"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"sync/atomic"
	"testing"
)

// Container health must still verify TLS and reject redirects after API enablement.

func TestHTTPSHealthcheck(t *testing.T) {
	var redirect atomic.Bool
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if redirect.Load() {
			w.Header().Set("Location", "/other")
			w.WriteHeader(302)
			return
		}
		if r.URL.Path != "/health" {
			t.Error("wrong health path")
		}
		w.WriteHeader(200)
	}))
	defer server.Close()
	cert := filepath.Join(t.TempDir(), "public-test-certificate.pem")
	if os.WriteFile(cert, pem.EncodeToMemory(&pem.Block{
		Type: "CERTIFICATE", Bytes: server.Certificate().Raw,
	}), 0600) != nil {
		t.Fatal("could not prepare synthetic certificate")
	}
	t.Setenv("API_TLS_CERT_FILE", cert)
	t.Setenv("NOTIFICATION_HEALTHCHECK_URL", server.URL+"/health")
	if healthcheck() != 0 {
		t.Fatal("valid HTTPS health rejected")
	}
	redirect.Store(true)
	if healthcheck() == 0 {
		t.Fatal("health check followed a redirect")
	}
	redirect.Store(false)
	t.Setenv("API_TLS_CERT_FILE", "missing-test-certificate.pem")
	if healthcheck() == 0 {
		t.Fatal("missing trust silently accepted")
	}
}
