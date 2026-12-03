package messaging

import (
	"context"
	"encoding/json"
	"io"
	"log/slog"
	"net"
	"testing"
	"time"

	contract "github.com/CheraX-AI/govai-agentic-platform/backend/pkg/notificationcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/notifications"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/templates"
	amqp "github.com/rabbitmq/amqp091-go"
)

type blockedNormalStore struct {
	release   chan struct{}
	attempted chan struct{}
}

func (s blockedNormalStore) Save(
	_ context.Context,
	n notifications.Notification,
) (notifications.SaveResult, error) {
	if n.Priority == contract.Normal {
		select {
		case s.attempted <- struct{}{}:
		default:
		}
		select {
		case <-s.release:
		default:
			return 0, notifications.ErrStorage
		}
	}
	return notifications.Saved, nil
}

type acknowledgement struct {
	ack    chan struct{}
	reject chan bool
}

func (a acknowledgement) Ack(_ uint64, multiple bool) error {
	if multiple {
		panic("batch ACK")
	}
	a.ack <- struct{}{}
	return nil
}
func (a acknowledgement) Nack(_ uint64, _, _ bool) error      { panic("unexpected NACK") }
func (a acknowledgement) Reject(_ uint64, requeue bool) error { a.reject <- requeue; return nil }

func TestBlockedNormalLaneDoesNotBlockSecurity(t *testing.T) {
	issuer := "https://identity.govai.test/realms/govai"
	renderer, _ := templates.New(issuer)
	store := blockedNormalStore{release: make(chan struct{}), attempted: make(chan struct{}, 1)}
	processor, _ := notifications.New(issuer, store, renderer)
	client := &Client{
		settings: Settings{Processor: processor},
		logger:   slog.New(slog.NewTextHandler(io.Discard, nil)),
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	normal := make(chan amqp.Delivery, 1)
	security := make(chan amqp.Delivery, 1)
	normalAck := acknowledgement{make(chan struct{}, 1), make(chan bool, 1)}
	securityAck := acknowledgement{make(chan struct{}, 1), make(chan bool, 1)}
	done := make(chan struct{}, 2)
	go func() { client.consume(ctx, "notifications.account.v1", normal); done <- struct{}{} }()
	go func() { client.consume(ctx, "notifications.security.v1", security); done <- struct{}{} }()
	defer func() {
		cancel()
		for range 2 {
			select {
			case <-done:
			case <-time.After(2 * time.Second):
				t.Error("consumer did not stop")
			}
		}
	}()
	event := contract.Event{
		ID:         "123e4567-e89b-42d3-a456-426614174000",
		Type:       contract.EmailVerified,
		Version:    1,
		Issuer:     issuer,
		Subject:    "citizen-1",
		OccurredAt: time.Now(),
	}
	body, _ := json.Marshal(event)
	normal <- amqp.Delivery{
		Body:         body,
		RoutingKey:   event.Type,
		Acknowledger: normalAck,
		DeliveryTag:  1,
	}
	select {
	case <-store.attempted:
	case <-time.After(time.Second):
		t.Fatal("normal lane never attempted storage")
	}
	event.Type = contract.LoginSucceeded
	body, _ = json.Marshal(event)
	security <- amqp.Delivery{
		Body:         body,
		RoutingKey:   event.Type,
		Acknowledger: securityAck,
		DeliveryTag:  1,
	}
	select {
	case <-securityAck.ack:
	case <-time.After(time.Second):
		t.Fatal("security blocked behind normal storage outage")
	}
	select {
	case <-normalAck.ack:
		t.Fatal("failed persistence was acknowledged")
	case <-normalAck.reject:
		t.Fatal("outage consumed broker redelivery budget")
	default:
	}
	close(store.release)
	select {
	case <-normalAck.ack:
	case <-time.After(2 * time.Second):
		t.Fatal("held delivery did not recover")
	}
	security <- amqp.Delivery{
		Body:         []byte(`{"arbitrary":"payload"}`),
		RoutingKey:   contract.LoginSucceeded,
		Acknowledger: securityAck,
		DeliveryTag:  2,
	}
	select {
	case requeue := <-securityAck.reject:
		if requeue {
			t.Fatal("poison event requeued")
		}
	case <-time.After(time.Second):
		t.Fatal("invalid event not rejected")
	}
}

// TestHandshakeCancellation covers a TCP peer that never completes AMQP startup.

func TestHandshakeCancellation(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	accepted := make(chan net.Conn, 1)
	go func() {
		connection, err := listener.Accept()
		if err == nil {
			accepted <- connection
		}
	}()
	client, err := New(Settings{
		URL:              "amqp://synthetic:synthetic@" + listener.Addr().String() + "/govai",
		SecurityPrefetch: 1, NormalPrefetch: 1,
	}, nil)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	finished := make(chan error, 1)
	go func() {
		_, err := client.connect(ctx)
		if err == nil {
			client.disconnect()
		}
		finished <- err
	}()
	select {
	case connection := <-accepted:
		defer connection.Close()
	case <-time.After(time.Second):
		t.Fatal("synthetic broker connection was not accepted")
	}
	cancel()
	select {
	case err := <-finished:
		if err == nil {
			t.Fatal("incomplete handshake reported success")
		}
	case <-time.After(time.Second):
		t.Fatal("cancelled handshake did not release the socket promptly")
	}
}
