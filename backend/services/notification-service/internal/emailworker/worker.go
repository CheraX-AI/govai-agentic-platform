// Package emailworker runs durable email attempts with independent priority lanes.
package emailworker

import (
	"context"
	"errors"
	"log/slog"
	"time"

	contract "github.com/CheraX-AI/govai-agentic-platform/backend/pkg/notificationcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/delivery"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/features/inbox"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/recipient"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/templates"
)

type Reservation struct {
	ID, Token, Notification, EventID string
	Owner                            inbox.Owner
	EventType, Locale                string
	Attempt                          int
}

type Store interface {
	ReserveEmail(context.Context, contract.Priority, time.Duration) (*Reservation, error)
	FinishEmail(context.Context, Reservation, delivery.Result, error) (delivery.Decision, error)
	ExpireEmailReservations(context.Context) (int64, error)
}
type Resolver interface {
	Resolve(context.Context, inbox.Owner, string) (recipient.Address, error)
}
type Sender interface {
	Send(context.Context, delivery.Message) (delivery.Result, error)
}

type Worker struct {
	store    Store
	resolver Resolver
	sender   Sender
	renderer *templates.Renderer
}

func New(
	store Store,
	resolver Resolver,
	sender Sender,
	renderer *templates.Renderer,
) (*Worker, error) {
	if store == nil || resolver == nil || sender == nil || renderer == nil {
		return nil, errors.New("invalid notification email worker configuration")
	}
	return &Worker{store: store, resolver: resolver, sender: sender, renderer: renderer}, nil
}

// Run is started once per priority. All provider calls and durable updates are bounded.

func (w *Worker) Run(ctx context.Context, priority contract.Priority) {
	for ctx.Err() == nil {
		worked, err := w.Step(ctx, priority)
		if err != nil && ctx.Err() == nil {
			slog.Warn("notification email attempt deferred; check dependencies")
		}
		if err != nil || !worked {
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

// Step persists a lease before any external lookup/send. Interrupted attempts are
// held as unknown; SMTP acceptance is never inferred from broker acknowledgement.

func (w *Worker) Step(ctx context.Context, priority contract.Priority) (bool, error) {
	ctx, cancel := context.WithTimeout(ctx, 55*time.Second)
	defer cancel()
	if _, err := w.store.ExpireEmailReservations(ctx); err != nil {
		return false, err
	}
	reservation, err := w.store.ReserveEmail(ctx, priority, time.Minute)
	if err != nil || reservation == nil {
		return false, err
	}
	text, err := w.renderer.RenderStoredEmail(
		reservation.Owner.Issuer,
		reservation.EventType,
		reservation.Locale,
	)
	if err != nil {
		return true, w.finish(ctx, *reservation, "template_unavailable", false)
	}
	address, err := w.resolver.Resolve(ctx, reservation.Owner, reservation.EventID)
	if err != nil {
		code, retry := "recipient_unavailable", true
		if errors.Is(err, recipient.ErrIneligible) {
			code, retry = "recipient_ineligible", false
		}
		return true, w.finish(ctx, *reservation, code, retry)
	}
	if ctx.Err() != nil {
		return true, ctx.Err()
	}
	result, sendErr := w.sender.Send(ctx, delivery.Message{
		ID: reservation.ID, Recipient: address.Email(), Subject: text.Subject, Body: text.Body,
	})
	_, err = w.store.FinishEmail(ctx, *reservation, result, sendErr)
	return true, err
}

func (w *Worker) finish(
	ctx context.Context,
	reservation Reservation,
	code string,
	retry bool,
) error {
	_, err := w.store.FinishEmail(ctx, reservation,
		delivery.Result{Status: "failed", Code: code, Retryable: retry}, delivery.ErrSubmission)
	return err
}
