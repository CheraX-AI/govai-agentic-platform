package app_test

import (
	"context"
	"encoding/json"
	"encoding/pem"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"sync/atomic"
	"testing"
	"time"

	contract "github.com/CheraX-AI/govai-agentic-platform/backend/pkg/notificationcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/app"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/external/postgres"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/features/inbox"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/features/preferences"
	"github.com/jackc/pgx/v5"
	amqp "github.com/rabbitmq/amqp091-go"
)

// TestBackgroundRuntime runs the actual app lifecycle, two broker consumers and
// optional email workers. Only identity lookup uses a synthetic HTTPS provider.

func TestBackgroundRuntime(t *testing.T) {
	if os.Getenv("NOTIFICATION_FLOW_FIXTURE") != "disposable" {
		t.Skip("isolated flow fixture required")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()
	password := os.Getenv("NOTIFICATION_FLOW_PASSWORD")
	setupBroker(t, ctx, password)
	settings := postgres.Config{
		Host:           "127.0.0.1",
		Port:           5432,
		Database:       "govai_notifications",
		Username:       "govai_notifications_owner",
		Password:       os.Getenv("NOTIFICATION_DB_OWNER_PASSWORD"),
		TLSMode:        "disable",
		Development:    true,
		MaxConnections: 2,
		Timeout:        5 * time.Second,
	}
	ownerDB, err := postgres.Open(ctx, settings)
	if err != nil {
		t.Fatal("fixture owner connection failed")
	}
	if err = ownerDB.Migrate(ctx); err != nil {
		ownerDB.Close()
		t.Fatal(err)
	}
	ownerDB.Close()
	settings.Username, settings.Password = "govai_notifications_app", os.Getenv(
		"NOTIFICATION_DB_APP_PASSWORD",
	)
	db, err := postgres.Open(ctx, settings)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	account := inbox.Owner{Issuer: fixtureIssuer, Subject: "synthetic-citizen"}
	if db.Replace(
		ctx,
		account,
		preferences.Channels{InAppEnabled: true, EmailEnabled: true},
	) != nil {
		t.Fatal("email opt-in failed")
	}
	var lookups atomic.Int32
	var rejectRecipient atomic.Bool
	identity := httptest.NewTLSServer(
		http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.Method != http.MethodPost || r.URL.Path != "/internal/notifications/recipient" ||
				r.Header.Get(
					"Authorization",
				) != "Bearer synthetic-service-token-32-characters-long" {
				w.WriteHeader(401)
				return
			}
			var input map[string]string
			if json.NewDecoder(r.Body).Decode(&input) != nil || input["issuer"] != account.Issuer ||
				input["subject"] != account.Subject ||
				input["event_id"] == "" {
				w.WriteHeader(404)
				return
			}
			if rejectRecipient.Load() {
				w.WriteHeader(404)
				return
			}
			lookups.Add(1)
			_ = json.NewEncoder(w).
				Encode(map[string]string{
					"event_id": input["event_id"],
					"issuer":   account.Issuer,
					"subject":  account.Subject,
					"email":    "synthetic-citizen@govai.test",
				})
		}),
	)
	defer identity.Close()
	ca := filepath.Join(t.TempDir(), "synthetic-ca.pem")
	if os.WriteFile(
		ca,
		pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: identity.Certificate().Raw}),
		0600,
	) != nil {
		t.Fatal("could not prepare fixture CA")
	}
	for name, value := range map[string]string{
		"NOTIFICATION_PROCESSING_ENABLED": "true", "NOTIFICATION_DATABASE_ENABLED": "true",
		"NOTIFICATION_TRUSTED_ISSUER": fixtureIssuer, "NOTIFICATION_ENV": "development",
		"NOTIFICATION_DB_HOST":              "127.0.0.1",
		"NOTIFICATION_DB_PORT":              "5432",
		"NOTIFICATION_DB_NAME":              "govai_notifications",
		"NOTIFICATION_DB_USER":              settings.Username,
		"NOTIFICATION_DB_PASSWORD":          settings.Password,
		"NOTIFICATION_DB_SSLMODE":           "disable",
		"NOTIFICATION_AUTH_RECIPIENT_URL":   identity.URL + "/internal/notifications/recipient",
		"NOTIFICATION_AUTH_RECIPIENT_TOKEN": "synthetic-service-token-32-characters-long",
		"NOTIFICATION_AUTH_CA_FILE":         ca,
	} {
		t.Setenv(name, value)
	}
	useLocalSMTP := os.Getenv("NOTIFICATION_FLOW_LOCAL_SMTP") == "true"
	var captured *atomic.Int32
	if useLocalSMTP {
		port, counter := localSMTP(t)
		captured = counter
		for key, value := range map[string]string{
			"EMAIL_ENABLED": "true",
			"SMTP_HOST":     "127.0.0.1",
			"SMTP_PORT":     port,
			"SMTP_FROM":     "synthetic@govai.test",
			"SMTP_TLS_MODE": "plain",
			"SMTP_USERNAME": "",
			"SMTP_PASSWORD": "",
			"SMTP_TIMEOUT":  "3s",
		} {
			t.Setenv(key, value)
		}
	}
	send := useLocalSMTP || os.Getenv("NOTIFICATION_FLOW_SEND") == "true"
	if !send {
		t.Setenv("EMAIL_ENABLED", "false")
	} else if !useLocalSMTP && os.Getenv("SMTP_HOST") != "sandbox.smtp.mailtrap.io" {
		t.Fatal("background fixture permits Mailtrap sandbox only")
	}
	brokerURL := url.URL{
		Scheme: "amqp",
		Host:   "127.0.0.1:5672",
		Path:   "/govai",
		User:   url.UserPassword("flow_consumer", password),
	}
	runtimeContext, stop := context.WithCancel(ctx)
	done := make(chan error, 1)
	go func() {
		done <- app.Run(runtimeContext, config.Config{
			Address:          "127.0.0.1:5003",
			BrokerURL:        brokerURL.String(),
			SecurityPrefetch: 2,
			NormalPrefetch:   1,
		})
	}()
	defer func() {
		stop()
		select {
		case err := <-done:
			if err != nil {
				t.Error("runtime shutdown failed")
			}
		case <-time.After(10 * time.Second):
			t.Error("runtime did not drain")
		}
	}()
	client := &http.Client{Timeout: time.Second}
	waitFor(t, ctx, func() bool {
		response, err := client.Get("http://127.0.0.1:5003/api/ready")
		if err != nil {
			return false
		}
		defer response.Body.Close()
		return response.StatusCode == http.StatusOK
	})
	t.Log("PASS: actual service readiness confirms schema and both active consumers")
	event := contract.Event{
		ID:         newID(t),
		Type:       contract.LoginSucceeded,
		Version:    1,
		Issuer:     account.Issuer,
		Subject:    account.Subject,
		OccurredAt: time.Now().UTC(),
	}
	body, _ := json.Marshal(event)
	pub := brokerChannel(t, "flow_publisher", password)
	if pub.Confirm(false) != nil {
		t.Fatal("publisher confirm setup failed")
	}
	for range 2 {
		pending, err := pub.PublishWithDeferredConfirmWithContext(
			ctx,
			"notifications",
			event.Type,
			true,
			false,
			amqp.Publishing{
				DeliveryMode: amqp.Persistent,
				ContentType:  "application/json",
				MessageId:    event.ID,
				Body:         body,
			},
		)
		if err != nil || pending == nil {
			t.Fatal("background dummy event publication failed")
		}
		if accepted, err := pending.WaitContext(ctx); err != nil || !accepted {
			t.Fatal("background publication not confirmed")
		}
	}

	// Read only safe aggregate state through the fixture admin, independently of workers.

	databaseURL := url.URL{
		Scheme:   "postgres",
		Host:     "127.0.0.1:5432",
		Path:     "/govai_notifications",
		User:     url.UserPassword(settings.Username, settings.Password),
		RawQuery: "sslmode=disable",
	}
	connection, err := pgx.Connect(ctx, databaseURL.String())
	if err != nil {
		t.Fatal("fixture SQL verification connection failed")
	}
	defer connection.Close(context.Background())
	var messageID string
	waitFor(t, ctx, func() bool {
		var count int
		if send {
			err := connection.QueryRow(ctx, "SELECT count(*), COALESCE(min(id::text),'') FROM "+
				"public.notification_deliveries WHERE status='submitted' AND "+
				"attempt_count=1").
				Scan(&count, &messageID)
			return err == nil && count == 1
		}
		return connection.QueryRow(ctx, "SELECT count(*) FROM public.notifications").
			Scan(&count) ==
			nil &&
			count == 1
	})
	waitFor(t, ctx, func() bool { return brokerAcknowledged(t, ctx, password) >= 2 })
	assertInbox(t, ctx, db, account)
	if send {
		if lookups.Load() != 1 {
			t.Fatal("expected one current verified recipient lookup")
		}
		if extra, err := db.ReserveEmail(
			ctx,
			contract.High,
			time.Minute,
		); err != nil ||
			extra != nil {
			t.Fatal("completed email eligible for resend")
		}
		if captured != nil && captured.Load() != 1 {
			t.Fatal("expected one message in local synthetic SMTP receiver")
		}
		t.Log(
			"PASS: background worker resolved recipient through protected auth" +
				" endpoint and persisted SMTP acceptance",
		)
		t.Logf(
			"Synthetic SMTP subject: Successful sign-in to your GovAI account;"+
				" Message-ID identifier: %s",
			messageID,
		)
		rejectRecipient.Store(true)
		failed := event
		failed.ID, failed.Type = newID(t), contract.PasswordChanged
		encoded, _ := json.Marshal(failed)
		pending, err := pub.PublishWithDeferredConfirmWithContext(
			ctx, "notifications", failed.Type, true, false,
			amqp.Publishing{DeliveryMode: amqp.Persistent, ContentType: "application/json",
				MessageId: failed.ID, Body: encoded},
		)
		if err != nil || pending == nil {
			t.Fatal("failure fixture publication failed")
		}
		if ok, err := pending.WaitContext(ctx); err != nil || !ok {
			t.Fatal("unconfirmed fixture")
		}
		waitFor(t, ctx, func() bool {
			var count int
			return connection.QueryRow(ctx, `
                SELECT count(*) FROM public.notification_dead_letters q
                JOIN public.notification_deliveries d ON d.id=q.delivery_id
                WHERE q.published_at IS NOT NULL AND d.status='failed'
            `).Scan(&count) == nil && count == 1
		})
		admin := brokerChannel(t, "flow_admin", password)
		dead, ok, err := admin.Get("notifications.dead.v1", false)
		if err != nil || !ok || dead.Type != "notification.email.failed.v1" ||
			dead.DeliveryMode != amqp.Persistent {
			t.Fatal("durable failure report missing")
		}
		var report map[string]any
		if json.Unmarshal(dead.Body, &report) != nil || len(report) != 4 ||
			report["delivery_id"] != dead.MessageId || report["code"] != "recipient_ineligible" ||
			report["attempts"] != float64(1) {
			t.Fatal("unsafe or mismatched report")
		}
		if dead.Ack(false) != nil {
			t.Fatal("failure report acknowledgment failed")
		}
		if captured != nil && captured.Load() != 1 {
			t.Fatal("permanent failure resent email")
		}
		t.Log("PASS: terminal failure persisted and confirmed in DLQ without recipient/body data")

		// Remove only the disposable route to prove mandatory returns preserve the report.
		if admin.QueueUnbind("notifications.dead.v1", "failed", "notifications.dead", nil) != nil {
			t.Fatal("could not isolate unroutable failure fixture")
		}
		failed.ID = newID(t)
		encoded, _ = json.Marshal(failed)
		pending, err = pub.PublishWithDeferredConfirmWithContext(
			ctx, "notifications", failed.Type, true, false,
			amqp.Publishing{DeliveryMode: amqp.Persistent, ContentType: "application/json",
				MessageId: failed.ID, Body: encoded},
		)
		if err != nil || pending == nil {
			t.Fatal("unroutable fixture publication failed")
		}
		if ok, err := pending.WaitContext(ctx); err != nil || !ok {
			t.Fatal("unconfirmed fixture")
		}
		var heldID string
		waitFor(t, ctx, func() bool {
			return connection.QueryRow(ctx, `
                SELECT q.delivery_id FROM public.notification_dead_letters q
                JOIN public.notification_deliveries d ON d.id=q.delivery_id
                JOIN public.notifications n ON n.id=d.notification_id
                WHERE n.event_id=$1 AND q.lease_token IS NOT NULL AND q.published_at IS NULL
            `, failed.ID).Scan(&heldID) == nil
		})
		// Wait past the publish return; the report must still be pending, with the same ID.
		time.Sleep(200 * time.Millisecond)
		var published bool
		if connection.QueryRow(ctx,
			"SELECT published_at IS NOT NULL FROM public.notification_dead_letters WHERE delivery_id=$1",
			heldID).Scan(&published) != nil || published {
			t.Fatal("unroutable publish marked complete")
		}
		if admin.QueueBind("notifications.dead.v1", "failed", "notifications.dead", false, nil) != nil {
			t.Fatal("could not restore disposable route")
		}
		if _, err := connection.Exec(ctx, `
            UPDATE public.notification_dead_letters
            SET lease_expires_at=now()-interval '1 second', next_attempt_at=now()
            WHERE delivery_id=$1
        `, heldID); err != nil {
			t.Fatal("could not advance fixture retry")
		}
		waitFor(t, ctx, func() bool {
			return connection.QueryRow(ctx,
				"SELECT published_at IS NOT NULL FROM public.notification_dead_letters WHERE delivery_id=$1",
				heldID).Scan(&published) == nil && published
		})
		recovered, ok, err := admin.Get("notifications.dead.v1", false)
		if err != nil || !ok || recovered.MessageId != heldID {
			t.Fatal("failure report not recovered")
		}
		if recovered.Ack(false) != nil {
			t.Fatal("recovered report acknowledgment failed")
		}
		if captured != nil && captured.Load() != 1 {
			t.Fatal("report retry resent email")
		}
		t.Log("PASS: unroutable report retained and retried with the same delivery ID")
	} else {
		if row, err := db.ReserveEmail(ctx, contract.High, time.Minute); err != nil || row == nil {
			t.Fatal("dummy email intent missing")
		}
		t.Log("PASS: automatic inbox processing; SMTP intentionally disabled")
	}
	t.Log(
		"PASS: two confirmed copies acknowledged by actual background " +
			"consumers; one notification and email intent",
	)
}

func waitFor(t *testing.T, ctx context.Context, condition func() bool) {
	t.Helper()
	timer := time.NewTimer(25 * time.Second)
	defer timer.Stop()
	tick := time.NewTicker(100 * time.Millisecond)
	defer tick.Stop()
	for {
		if condition() {
			return
		}
		select {
		case <-ctx.Done():
			t.Fatal("flow context expired")
		case <-timer.C:
			t.Fatal("background flow condition timed out")
		case <-tick.C:
		}
	}
}

func brokerAcknowledged(t *testing.T, ctx context.Context, password string) int {
	t.Helper()
	request, _ := http.NewRequestWithContext(
		ctx,
		http.MethodGet,
		"http://127.0.0.1:15672/api/queues/govai/notifications.security.v1",
		nil,
	)
	request.SetBasicAuth("flow_admin", password)
	response, err := (&http.Client{Timeout: time.Second}).Do(request)
	if err != nil {
		return 0
	}
	defer response.Body.Close()
	var state struct {
		Stats struct {
			Ack int `json:"ack"`
		} `json:"message_stats"`
	}
	if json.NewDecoder(response.Body).Decode(&state) != nil {
		return 0
	}
	return state.Stats.Ack
}
