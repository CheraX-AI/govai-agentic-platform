package emailworker

import (
	"context"
	"log/slog"
	"time"
)

// Failure contains operational references only, never an address or message body.

type Failure struct {
	DeliveryID string `json:"delivery_id"`
	EventType  string `json:"event_type"`
	Code       string `json:"code"`
	Attempts   int    `json:"attempts"`
	Lease      string `json:"-"`
}

type FailureStore interface {
	ClaimFailure(context.Context) (*Failure, error)
	CompleteFailure(context.Context, Failure) error
}

type FailurePublisher interface {
	PublishFailure(context.Context, Failure) error
}

// DispatchFailures never resends email. A lost confirm may repeat the same delivery ID.

func DispatchFailures(ctx context.Context, store FailureStore, broker FailurePublisher) {
	for ctx.Err() == nil {
		attempt, cancel := context.WithTimeout(ctx, 10*time.Second)
		failure, err := store.ClaimFailure(attempt)
		if err == nil && failure != nil {
			err = broker.PublishFailure(attempt, *failure)
			if err == nil {
				err = store.CompleteFailure(attempt, *failure)
			}
		}
		cancel()
		if err != nil && ctx.Err() == nil {
			slog.Warn("notification failure report deferred; durable record retained")
		}
		if failure == nil || err != nil {
			timer := time.NewTimer(time.Second)
			select {
			case <-ctx.Done():
				timer.Stop()
				return
			case <-timer.C:
			}
		}
	}
}
