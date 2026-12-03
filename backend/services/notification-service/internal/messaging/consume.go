package messaging

import (
	"context"
	"errors"
	"sync"
	"time"

	contract "github.com/CheraX-AI/govai-agentic-platform/backend/pkg/notificationcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/notifications"
	amqp "github.com/rabbitmq/amqp091-go"
)

func (c *Client) ProcessingReady() bool {
	c.mu.RLock()
	defer c.mu.RUnlock()
	return c.processing && c.connection != nil && !c.connection.IsClosed() &&
		c.security != nil && !c.security.IsClosed() && c.normal != nil && !c.normal.IsClosed()
}

// A session owns both consumers. Disconnecting requeues unacknowledged messages;
// goroutines finish before the next session starts or the database is closed.

func (c *Client) consumeSession(ctx context.Context, connection *amqp.Connection) {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	c.mu.RLock()
	security, normal := c.security, c.normal
	c.mu.RUnlock()
	securityMessages, err := security.Consume(
		"notifications.security.v1",
		"govai-security",
		false,
		false,
		false,
		false,
		nil,
	)
	if err != nil {
		c.disconnect()
		return
	}
	normalMessages, err := normal.Consume(
		"notifications.account.v1",
		"govai-account",
		false,
		false,
		false,
		false,
		nil,
	)
	if err != nil {
		c.disconnect()
		return
	}
	closed := connection.NotifyClose(make(chan *amqp.Error, 1))
	securityClosed := security.NotifyClose(make(chan *amqp.Error, 1))
	normalClosed := normal.NotifyClose(make(chan *amqp.Error, 1))
	securityCancelled := security.NotifyCancel(make(chan string, 1))
	normalCancelled := normal.NotifyCancel(make(chan string, 1))
	done := make(chan struct{}, 2)
	var workers sync.WaitGroup
	for _, lane := range []struct {
		queue    string
		messages <-chan amqp.Delivery
	}{
		{
			"notifications.security.v1",
			securityMessages,
		}, {
			"notifications.account.v1",
			normalMessages,
		},
	} {
		workers.Add(1)
		go func(queue string, messages <-chan amqp.Delivery) {
			defer workers.Done()
			defer func() { done <- struct{}{} }()
			c.consume(ctx, queue, messages)
		}(lane.queue, lane.messages)
	}
	c.mu.Lock()
	c.processing = true
	c.mu.Unlock()
	select {
	case <-ctx.Done():
	case <-closed:
	case <-securityClosed:
	case <-normalClosed:
	case <-securityCancelled:
	case <-normalCancelled:
	case <-done:
	}
	cancel()
	c.disconnect()
	workers.Wait()
}

func (c *Client) consume(ctx context.Context, queue string, messages <-chan amqp.Delivery) {
	for {
		select {
		case <-ctx.Done():
			return
		case message, open := <-messages:
			if !open {
				return
			}
			for ctx.Err() == nil {
				attempt, cancel := context.WithTimeout(ctx, 10*time.Second)
				_, err := c.settings.Processor.Handle(attempt, notifications.Delivery{
					Body: message.Body, RoutingKey: message.RoutingKey, Queue: queue,
					Acknowledge: func() error { return message.Ack(false) },
				})
				cancel()
				if err == nil {
					break
				}
				if errors.Is(err, contract.ErrInvalid) || errors.Is(err, contract.ErrTooLarge) ||
					errors.Is(err, notifications.ErrConflict) {

					// The topology supplies durable dead-letter routing for poison messages.

					if message.Reject(false) != nil {
						return
					}
					c.logger.Warn("invalid notification event rejected")
					break
				}
				if errors.Is(err, notifications.ErrAcknowledgment) {
					return
				}

				// Hold the delivery during dependency outages. Repeated NACK/requeue
				// would exhaust the broker poison-message budget during a DB outage.

				c.logger.Warn("notification persistence deferred; event remains unacknowledged")
				if !pause(ctx, time.Second) {
					return
				}
			}
		}
	}
}
