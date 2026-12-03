// Package app_test verifies the connected path in disposable local containers.
package app_test

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"testing"
	"time"

	contract "github.com/CheraX-AI/govai-agentic-platform/backend/pkg/notificationcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/delivery"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/external/postgres"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/features/inbox"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/features/preferences"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/notifications"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/templates"
	amqp "github.com/rabbitmq/amqp091-go"
)

const fixtureIssuer = "https://synthetic.govai.test/realms/govai"

// TestSandboxFlow publishes one dummy event through the repository's real topology.
// Login, auth outbox and verified-recipient lookup remain separate integration steps.

func TestSandboxFlow(t *testing.T) {
	if os.Getenv("NOTIFICATION_FLOW_FIXTURE") != "disposable" {
		t.Skip("run scripts/test-sandbox-flow.ps1 with isolated fixtures")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()
	admin := os.Getenv("NOTIFICATION_FLOW_PASSWORD")
	if admin == "" {
		t.Fatal("missing fixture credentials")
	}
	setupBroker(t, ctx, admin)
	dbSettings := postgres.Config{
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
	ownerDB, err := postgres.Open(ctx, dbSettings)
	if err != nil {
		t.Fatal("fixture owner connection failed")
	}
	if err := ownerDB.Migrate(ctx); err != nil {
		ownerDB.Close()
		t.Fatal("fixture migration failed")
	}
	ownerDB.Close()
	dbSettings.Username, dbSettings.Password = "govai_notifications_app", os.Getenv(
		"NOTIFICATION_DB_APP_PASSWORD",
	)
	db, err := postgres.Open(ctx, dbSettings)
	if err != nil {
		t.Fatal("fixture application connection failed")
	}
	defer db.Close()
	account := inbox.Owner{Issuer: fixtureIssuer, Subject: "synthetic-citizen"}
	if err := db.Replace(
		ctx,
		account,
		preferences.Channels{InAppEnabled: true, EmailEnabled: true},
	); err != nil {
		t.Fatal("fixture email opt-in failed")
	}
	renderer, err := templates.New(fixtureIssuer)
	if err != nil {
		t.Fatal(err)
	}
	processor, err := notifications.New(fixtureIssuer, db, renderer)
	if err != nil {
		t.Fatal(err)
	}
	event := contract.Event{
		ID: newID(t), Type: contract.LoginSucceeded, Version: contract.Version,
		Issuer: account.Issuer, Subject: account.Subject, OccurredAt: time.Now().UTC(),
	}
	body, err := json.Marshal(event)
	if err != nil {
		t.Fatal("could not encode fixture event")
	}
	publisher := brokerChannel(t, "flow_publisher", admin)
	if publisher.Confirm(false) != nil {
		t.Fatal("publisher confirms unavailable")
	}
	returns := publisher.NotifyReturn(make(chan amqp.Return, 1))
	pending, err := publisher.PublishWithDeferredConfirmWithContext(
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
		t.Fatal("dummy publication failed")
	}
	accepted, err := pending.WaitContext(ctx)
	if err != nil || !accepted {
		t.Fatal("dummy publication was not confirmed")
	}
	select {
	case <-returns:
		t.Fatal("dummy event was unroutable")
	default:
	}
	t.Log("PASS: persistent dummy sign-in event confirmed by RabbitMQ")

	// Close the first consumer with an unacknowledged, already committed event.
	// The second consumer must recognize a real broker redelivery and ACK it.

	first := brokerChannel(t, "flow_consumer", admin)
	message := receive(t, ctx, first)
	result, err := processor.Handle(ctx, notifications.Delivery{
		Body: message.Body, RoutingKey: message.RoutingKey, Queue: "notifications.security.v1",
		Acknowledge: func() error {
			assertInbox(t, ctx, db, account)
			return errors.New("simulated lost ACK")
		},
	})
	if result != notifications.Saved || !errors.Is(err, notifications.ErrAcknowledgment) {
		t.Fatal("save-before-ACK behavior failed")
	}
	if first.Close() != nil {
		t.Fatal("could not simulate consumer interruption")
	}
	second := brokerChannel(t, "flow_consumer", admin)
	message = receive(t, ctx, second)
	if !message.Redelivered {
		t.Fatal("broker did not mark redelivery")
	}
	result, err = processor.Handle(ctx, notifications.Delivery{
		Body: message.Body, RoutingKey: message.RoutingKey, Queue: "notifications.security.v1",
		Acknowledge: func() error { return message.Ack(false) },
	})
	if err != nil || result != notifications.Duplicate {
		t.Fatal("redelivery did not deduplicate and ACK")
	}
	assertInbox(t, ctx, db, account)
	if second.Cancel("flow-check", false) != nil {
		t.Fatal("consumer did not stop cleanly")
	}
	t.Log("PASS: PostgreSQL commit precedes ACK; real redelivery creates one inbox row")
	for _, queue := range []string{"notifications.security.v1", "notifications.account.v1"} {
		state, err := publisherQueue(t, admin, queue)
		if err != nil || state.Messages != 0 {
			t.Fatal("unexpected messages remain after ACK or event reached wrong lane")
		}
	}

	reservation, err := db.ReserveEmail(ctx, contract.High, time.Minute)
	if err != nil || reservation == nil || reservation.Owner != account ||
		reservation.EventType != event.Type || reservation.Attempt != 1 {
		t.Fatal("committed email delivery was not reserved correctly")
	}
	if extra, err := db.ReserveEmail(ctx, contract.High, time.Minute); err != nil || extra != nil {
		t.Fatal("duplicate or already leased email was reserved")
	}
	if os.Getenv("NOTIFICATION_FLOW_SEND") != "true" {
		t.Log("PASS: connected broker/storage test; SMTP not requested")
		return
	}
	settings, enabled, err := config.LoadSMTP()
	if err != nil || !enabled || settings.Host != "sandbox.smtp.mailtrap.io" ||
		(settings.TLSMode != "starttls" && settings.TLSMode != "tls") ||
		settings.Username == "" || settings.Password == "" {
		t.Fatal("Mailtrap sandbox SMTP settings are incomplete; no mail sent")
	}
	sender, err := delivery.New(settings)
	if err != nil {
		t.Fatal("SMTP transport configuration failed")
	}
	text, err := renderer.RenderEmail(event)
	if err != nil || text.Locale != reservation.Locale {
		t.Fatal("approved email template unavailable")
	}

	// A fixed synthetic recipient is allowed only in this Mailtrap-only test.
	// Production must resolve the owner's current verified email through auth.

	t.Logf("Synthetic Mailtrap Message-ID identifier: %s", reservation.ID)
	submission, sendErr := sender.Send(ctx, delivery.Message{
		ID: reservation.ID, Recipient: "synthetic-citizen@govai.test",
		Subject: text.Subject,
		Body:    "SYNTHETIC INTEGRATION TEST — no real account login.\n\n" + text.Body,
	})
	decision, err := db.FinishEmail(ctx, *reservation, submission, sendErr)
	if err != nil || sendErr != nil || decision.Action != delivery.Submitted {
		t.Fatalf(
			"SMTP did not complete: status=%s code=%s; inspect Mailtrap before rerunning",
			submission.Status,
			submission.Code,
		)
	}
	if again, err := db.ReserveEmail(ctx, contract.High, time.Minute); err != nil || again != nil {
		t.Fatal("completed email delivery became eligible again")
	}
	assertInbox(t, ctx, db, account)
	t.Log(
		"PASS: one email accepted by Mailtrap; delivery completion persisted; inbox remains unread",
	)
	t.Logf("Mailtrap subject: %s; Message-ID identifier: %s", text.Subject, reservation.ID)
}

func newID(t *testing.T) string {
	t.Helper()
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		t.Fatal("could not create synthetic identifier")
	}
	b[6], b[8] = b[6]&0x0f|0x40, b[8]&0x3f|0x80
	return fmt.Sprintf("%x-%x-%x-%x-%x", b[:4], b[4:6], b[6:8], b[8:10], b[10:])
}

func assertInbox(t *testing.T, ctx context.Context, db *postgres.Database, owner inbox.Owner) {
	t.Helper()
	page, err := db.List(ctx, owner, inbox.Page{Limit: 10})
	if err != nil || len(page.Items) != 1 || page.Items[0].EventType != contract.LoginSucceeded {
		t.Fatal("inbox does not contain exactly one sign-in notification")
	}
	count, err := db.UnreadCount(ctx, owner)
	if err != nil || count != 1 {
		t.Fatal("unexpected unread state")
	}
}

func brokerChannel(t *testing.T, username, password string) *amqp.Channel {
	t.Helper()
	u := url.URL{
		Scheme: "amqp",
		Host:   "127.0.0.1:5672",
		Path:   "/govai",
		User:   url.UserPassword(username, password),
	}
	connection, err := amqp.Dial(u.String())
	if err != nil {
		t.Fatal("fixture broker connection failed")
	}
	t.Cleanup(func() { _ = connection.Close() })
	channel, err := connection.Channel()
	if err != nil {
		t.Fatal("fixture broker channel failed")
	}
	return channel
}

func receive(t *testing.T, ctx context.Context, channel *amqp.Channel) amqp.Delivery {
	t.Helper()
	if channel.Qos(1, 0, false) != nil {
		t.Fatal("consumer prefetch setup failed")
	}
	messages, err := channel.Consume(
		"notifications.security.v1",
		"flow-check",
		false,
		false,
		false,
		false,
		nil,
	)
	if err != nil {
		t.Fatal("restricted consumer could not subscribe")
	}
	select {
	case message, open := <-messages:
		if !open {
			t.Fatal("consumer closed before delivery")
		}
		return message
	case <-ctx.Done():
		t.Fatal("timed out waiting for dummy event")
		return amqp.Delivery{}
	}
}

func setupBroker(t *testing.T, ctx context.Context, password string) {
	t.Helper()
	for _, user := range []struct{ name, write, read string }{
		{"flow_publisher", "^notifications$", "^$"},
		{
			"flow_consumer",
			"^notifications\\.(retry|dead)$",
			"^notifications\\.(security|account)\\.v1$",
		},
	} {
		for _, entry := range []struct {
			path string
			data any
		}{
			{"users/" + user.name, map[string]string{"password": password, "tags": ""}},
			{
				"permissions/govai/" + user.name,
				map[string]string{
					"configure": "^$",
					"write":     user.write,
					"read":      user.read,
				},
			},
		} {
			body, _ := json.Marshal(entry.data)
			request, _ := http.NewRequestWithContext(
				ctx,
				http.MethodPut,
				"http://127.0.0.1:15672/api/"+entry.path,
				bytes.NewReader(body),
			)
			request.SetBasicAuth("flow_admin", password)
			request.Header.Set("Content-Type", "application/json")
			response, err := (&http.Client{Timeout: 5 * time.Second}).Do(request)
			if err != nil {
				t.Fatal("fixture broker permissions unavailable")
			}
			_ = response.Body.Close()
			if response.StatusCode < 200 || response.StatusCode >= 300 {
				t.Fatal("fixture broker permissions rejected")
			}
		}
	}
}

func publisherQueue(t *testing.T, password, name string) (amqp.Queue, error) {
	t.Helper()

	// Inspection requires configure permission, so use the fixture admin only here.

	return brokerChannel(t, "flow_admin", password).QueueInspect(name)
}
