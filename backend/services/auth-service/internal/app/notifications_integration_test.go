package app

import (
	"context"
	"net/url"
	"os"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/external/postgres"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/external/rabbitmq"
)

func TestNotificationRuntimeDatabase(t *testing.T) {
	password := os.Getenv("GOVAI_OUTBOX_TEST_PASSWORD")
	if password == "" {
		t.Skip("opt-in: isolated outbox helper required")
	}
	endpoint := &url.URL{
		Scheme: "postgres", Host: "127.0.0.1:5432", Path: "/govai_auth_outbox_test",
		User: url.UserPassword("govai_auth_app", password), RawQuery: "sslmode=disable",
	}
	pool, err := postgres.Open(context.Background(), endpoint.String())
	if err != nil {
		t.Fatal("runtime test probe unavailable")
	}
	defer pool.Close()

	// The broker port is closed on purpose: an outage must not stop the publisher from starting
	settings := config.NotificationEvents{
		Publisher: rabbitmq.Config{
			Host: "127.0.0.1", Port: 1, Scheme: "amqp", VHost: "govai",
			Username: "synthetic", Password: "synthetic-password", Development: true,
			Issuer: "https://identity.test/realms/outbox-test", Timeout: 150 * time.Millisecond,
		},
	}
	app := &App{}
	if err := app.prepareOutboxPublisher(context.Background(), settings, pool); err != nil {
		t.Fatal("broker outage incorrectly prevented publisher startup")
	}
	stop := app.startNotificationWorkers(context.Background())
	deadline := time.Now().Add(3 * time.Second)
	observed := false
	for time.Now().Before(deadline) {
		var count int
		err := pool.QueryRow(context.Background(), `
SELECT count(*) FROM auth.notification_outbox
WHERE published_at IS NULL AND last_error_code='broker_unavailable'`).Scan(&count)
		if err == nil && count > 0 {
			observed = true
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	stopped := make(chan struct{})
	go func() { stop(); close(stopped) }()
	select {
	case <-stopped:
	case <-time.After(3 * time.Second):
		t.Fatal("notification workers were not joined during shutdown")
	}
	if !observed {
		t.Fatal("startup did not run notification workers")
	}
}
