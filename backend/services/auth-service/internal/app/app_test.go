package app

import (
	"context"
	"crypto/tls"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/config"
)

func TestNewRefusesIncompleteConfiguration(t *testing.T) {
	t.Setenv("API_TLS_CERT_FILE", "missing-cert.pem")
	t.Setenv("API_TLS_KEY_FILE", "missing-key.pem")
	a, err := New(context.Background(), Config{Base: config.Config{Port: "5001"}})
	if err == nil || a != nil {
		t.Fatalf("got app=%v err=%v, want startup failure", a != nil, err)
	}
}

func TestCloseRunsNewestFirstAndOnlyOnce(t *testing.T) {
	var order []int
	a := &App{}
	a.onClose(func() { order = append(order, 1) })
	a.onClose(func() { order = append(order, 2) })

	a.Close()
	a.Close()
	if len(order) != 2 || order[0] != 2 || order[1] != 1 {
		t.Fatalf("close order = %v, want [2 1]", order)
	}
}

func TestRunStopsWhenContextIsCanceled(t *testing.T) {
	// Borrow a synthetic certificate from an httptest TLS server
	fixture := httptest.NewTLSServer(http.NotFoundHandler())
	certificate := fixture.TLS.Certificates[0]
	fixture.Close()

	a := &App{server: &http.Server{
		Addr:      "127.0.0.1:0",
		Handler:   http.NotFoundHandler(),
		TLSConfig: &tls.Config{MinVersion: tls.VersionTLS12, Certificates: []tls.Certificate{certificate}},
	}}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- a.Run(ctx) }()

	cancel()
	select {
	case err := <-done:
		if err != nil {
			t.Fatalf("Run returned %v after cancel", err)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("Run did not stop after cancel")
	}
}
