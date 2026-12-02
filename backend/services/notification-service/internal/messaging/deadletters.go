package messaging

import (
	"context"
	"encoding/json"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/emailworker"
	amqp "github.com/rabbitmq/amqp091-go"
)

// A separate channel prevents publishing from consuming the lanes' acknowledgements.

func (c *Client) PublishFailure(ctx context.Context, failure emailworker.Failure) error {
	c.mu.RLock()
	connection := c.connection
	c.mu.RUnlock()
	if connection == nil || connection.IsClosed() {
		return ErrConnection
	}
	channel, err := connection.Channel()
	if err != nil {
		return ErrConnection
	}
	defer channel.Close()
	stop := context.AfterFunc(ctx, func() { _ = channel.Close() })
	defer stop()
	returned := channel.NotifyReturn(make(chan amqp.Return, 1))
	confirmed := channel.NotifyPublish(make(chan amqp.Confirmation, 1))
	closed := channel.NotifyClose(make(chan *amqp.Error, 1))
	if channel.Confirm(false) != nil {
		return ErrConnection
	}
	body, err := json.Marshal(failure)
	if err != nil {
		return ErrConnection
	}
	err = channel.PublishWithContext(ctx, "notifications.dead", "failed", true, false,
		amqp.Publishing{
			ContentType: "application/json", Type: "notification.email.failed.v1",
			DeliveryMode: amqp.Persistent, MessageId: failure.DeliveryID,
			Timestamp: time.Now().UTC(), Body: body,
		})
	if err != nil {
		return ErrConnection
	}
	select {
	case <-ctx.Done():
		return ErrConnection
	case <-closed:
		return ErrConnection
	case <-returned:
		return ErrConnection
	case confirm, open := <-confirmed:
		if !open || !confirm.Ack {
			return ErrConnection
		}

		// The broker sends basic.return before its confirm for an unroutable publish.

		select {
		case <-returned:
			return ErrConnection
		default:
			return nil
		}
	}
}
