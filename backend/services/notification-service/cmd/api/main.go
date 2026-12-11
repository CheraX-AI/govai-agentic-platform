package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"io"
	"log/slog"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/app"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/config"
	"github.com/joho/godotenv"
)

// main keeps dependency creation and runtime work in focused internal packages.

func main() {
	if len(os.Args) == 2 && os.Args[1] == "-healthcheck" {
		os.Exit(healthcheck())
	}
	if run() != nil {
		slog.Error("notification service stopped; check configuration and availability")
		os.Exit(1)
	}
}

func run() error {
	if err := godotenv.Load(".env"); err != nil && !os.IsNotExist(err) {
		return config.ErrConfig
	}
	settings, err := config.Load()
	if err != nil {
		return err
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	return app.Run(ctx, settings)
}

func healthcheck() int {
	endpoint := os.Getenv("NOTIFICATION_HEALTHCHECK_URL")
	secure := os.Getenv("API_TLS_CERT_FILE") != ""
	if endpoint == "" {
		endpoint = "http://127.0.0.1:5003/health"
		if secure {
			endpoint = "https://127.0.0.1:5003/health"
		}
	}
	u, err := url.Parse(endpoint)
	if err != nil || u.Hostname() == "" || u.User != nil || u.Path != "/health" ||
		u.RawQuery != "" || u.Fragment != "" ||
		(secure && u.Scheme != "https") || (!secure && u.Scheme != "http") {
		return 1
	}
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.Proxy = nil
	defer transport.CloseIdleConnections()
	if secure {
		roots, err := x509.SystemCertPool()
		if err != nil {
			roots = x509.NewCertPool()
		}
		data, err := os.ReadFile(os.Getenv("API_TLS_CERT_FILE"))
		if err != nil || !roots.AppendCertsFromPEM(data) {
			return 1
		}
		transport.TLSClientConfig = &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: roots}
	}
	client := http.Client{Timeout: 2 * time.Second, Transport: transport,
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
	response, err := client.Get(endpoint)
	if err != nil {
		return 1
	}
	defer response.Body.Close()
	_, _ = io.Copy(io.Discard, io.LimitReader(response.Body, 4096))
	if response.StatusCode != http.StatusOK {
		return 1
	}
	return 0
}
