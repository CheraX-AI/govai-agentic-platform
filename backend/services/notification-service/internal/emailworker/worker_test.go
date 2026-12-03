package emailworker

import (
	"context"
	"errors"
	"testing"
	"time"

	contract "github.com/CheraX-AI/govai-agentic-platform/backend/pkg/notificationcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/delivery"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/features/inbox"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/recipient"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/templates"
)

type testStore struct {
	row       *Reservation
	reserved  bool
	result    delivery.Result
	finishErr error
}

func (s *testStore) ReserveEmail(
	context.Context,
	contract.Priority,
	time.Duration,
) (*Reservation, error) {
	s.reserved = true
	return s.row, nil
}
func (s *testStore) ExpireEmailReservations(context.Context) (int64, error) { return 0, nil }

func (s *testStore) FinishEmail(
	_ context.Context,
	r Reservation,
	result delivery.Result,
	err error,
) (delivery.Decision, error) {
	s.result = result
	if s.finishErr != nil {
		return delivery.Decision{}, s.finishErr
	}
	return delivery.Decide(r.Attempt, time.Now(), result, err)
}

type testResolver struct {
	store   *testStore
	failure error
}

func (r testResolver) Resolve(context.Context, inbox.Owner, string) (recipient.Address, error) {
	if !r.store.reserved {
		panic("lookup occurred before lease reservation")
	}
	return recipient.Address{}, r.failure
}

type testSender struct {
	calls   int
	result  delivery.Result
	failure error
}

func (s *testSender) Send(context.Context, delivery.Message) (delivery.Result, error) {
	s.calls++
	return s.result, s.failure
}

func TestWorkerFailureDisposition(t *testing.T) {
	issuer := "https://identity.govai.test/realms/govai"
	renderer, _ := templates.New(issuer)
	for _, scenario := range []struct {
		name    string
		lookup  error
		result  delivery.Result
		sendErr error
		code    string
		sent    int
	}{
		{"unverified", recipient.ErrIneligible, delivery.Result{}, nil, "recipient_ineligible", 0},
		{
			"provider_down",
			recipient.ErrUnavailable,
			delivery.Result{},
			nil,
			"recipient_unavailable",
			0,
		},
		{
			"accepted",
			nil,
			delivery.Result{
				Status: "submitted",
				Code:   "smtp_accepted",
			},
			nil,
			"smtp_accepted",
			1,
		},
		{
			"ambiguous",
			nil,
			delivery.Result{
				Status: "unknown",
				Code:   "submission_unknown",
			},
			delivery.ErrUnknown,
			"submission_unknown",
			1,
		},
	} {
		t.Run(scenario.name, func(t *testing.T) {
			store := &testStore{
				row: &Reservation{
					ID:      "123e4567-e89b-42d3-a456-426614174000",
					Attempt: 1,
					Owner: inbox.Owner{
						Issuer:  issuer,
						Subject: "citizen-1",
					},
					EventType: contract.LoginSucceeded,
					Locale:    "en",
				},
			}
			sender := &testSender{result: scenario.result, failure: scenario.sendErr}
			worker, err := New(store, testResolver{store, scenario.lookup}, sender, renderer)
			if err != nil {
				t.Fatal(err)
			}
			worked, err := worker.Step(context.Background(), contract.High)
			if !worked || err != nil || sender.calls != scenario.sent ||
				store.result.Code != scenario.code {
				t.Fatal("unexpected delivery disposition")
			}
			store.finishErr = errors.New("database unavailable")
			if _, err := worker.Step(context.Background(), contract.High); err == nil {
				t.Fatal("completion persistence failure hidden")
			}
		})
	}
}
