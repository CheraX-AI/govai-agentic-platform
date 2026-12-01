package registration

import (
	"context"
	"errors"
	"time"
)

// Expiry work is internal. It never searches or deletes users by email/NIC.
type ExpiryCandidate struct {
	privateValue
	Issuer, Key, OperationID string
	Deadline, QuarantinedAt  time.Time
	Stage                    string
}

type ExpiryStore interface {
	RegistrationJournal
	ExpiryCandidates(context.Context, string, int) ([]ExpiryCandidate, error)
	ExpiryState(context.Context, Operation) (ExpiryCandidate, error)
	ExpiryCheckpoint(context.Context, Operation, string) error
	RemoveExpiredRegistration(context.Context, Operation) error
}

type ExpiryAdmin interface {
	SupportsSafeExpiry() bool
	ReadOwned(context.Context, string, string) (Identity, error)
	DeleteUnverifiedOwned(context.Context, string, string) (bool, error)
}

type ExpiryResult struct{ Removed, Preserved, Pending int }

// ExpireRegistrations uses the registration lock across remote calls, but never
// holds a database transaction during HTTP. A persisted quarantine makes crash
// recovery possible. The final verification check/removal must be atomic inside
// Keycloak; ordinary Admin REST read/delete is deliberately unsupported.
func ExpireRegistrations(ctx context.Context, store ExpiryStore, admin ExpiryAdmin, issuer string, now time.Time) (ExpiryResult, error) {
	var result ExpiryResult
	if store == nil || admin == nil || !admin.SupportsSafeExpiry() || issuer == "" || now.IsZero() {
		return result, serviceError("registration_expiry_unavailable")
	}
	candidates, err := store.ExpiryCandidates(ctx, issuer, 20)
	if err != nil {
		return result, serviceError("registration_expiry_unavailable")
	}
	for _, candidate := range candidates {
		if candidate.Issuer != issuer || candidate.Deadline.IsZero() || now.Before(candidate.Deadline) {
			continue
		}
		work, cancel := context.WithTimeout(ctx, 25*time.Second)
		outcome := expireRegistration(work, store, admin, candidate, now)
		cancel()
		switch outcome {
		case "removed":
			result.Removed++
		case "verified":
			result.Preserved++
		default:
			result.Pending++
		}
		if ctx.Err() != nil {
			return result, serviceError("registration_expiry_unavailable")
		}
	}
	return result, nil
}

func expireRegistration(ctx context.Context, store ExpiryStore, admin ExpiryAdmin, candidate ExpiryCandidate, now time.Time) string {
	owned, err := store.Open(ctx, candidate.Issuer, candidate.Key)
	if err != nil {
		return "pending"
	}
	defer func() {
		cleanup, cancel := context.WithTimeout(context.Background(), time.Second)
		defer cancel()
		_ = owned.Close(cleanup)
	}()
	work, cancel := context.WithCancel(ctx)
	stop := context.AfterFunc(owned.Context(), cancel)
	defer stop()
	defer cancel()
	ctx = work
	op := owned.Snapshot()
	if ctx.Err() != nil || op.OperationID != candidate.OperationID || op.Phase != Completed || op.EmailState != "request_accepted" || op.Subject == "" {
		return "pending"
	}
	// Reload after acquiring ownership: another worker may have completed work
	// while this candidate was waiting for the same operation lock.
	candidate, err = store.ExpiryState(ctx, op)
	if err != nil || candidate.Deadline.IsZero() || now.Before(candidate.Deadline) {
		return "pending"
	}
	if candidate.Stage != "pending" && candidate.Stage != "quarantined" && candidate.Stage != "deleting" {
		return "pending"
	}
	// Rotate attempted work to the back of the queue, including provider failures.
	if store.ExpiryCheckpoint(ctx, op, "touch") != nil {
		return "pending"
	}
	u, err := admin.ReadOwned(ctx, op.Subject, op.OperationID)
	if err != nil {
		// Only a recorded cleanup intent permits reconciliation of a missing user.
		if candidate.Stage == "deleting" && adminMissing(err) && store.RemoveExpiredRegistration(ctx, op) == nil {
			return "removed"
		}
		return "pending"
	}
	if u.Subject != op.Subject {
		return "pending"
	}
	if u.EmailVerified {
		if store.ExpiryCheckpoint(ctx, op, "verified") != nil {
			return "pending"
		}
		return "verified"
	}
	if !u.Enabled {
		return "pending"
	} // Preserve administrator-disabled accounts.
	if candidate.Stage == "pending" {
		// Record intent before any deletion so a crash cannot lose cleanup ownership.
		if store.ExpiryCheckpoint(ctx, op, "quarantined") != nil {
			return "pending"
		}
		candidate.QuarantinedAt = now
	}
	if candidate.QuarantinedAt.IsZero() {
		return "pending"
	}
	if store.ExpiryCheckpoint(ctx, op, "deleting") != nil {
		return "pending"
	}
	deleted, err := admin.DeleteUnverifiedOwned(ctx, op.Subject, op.OperationID)
	if err != nil || !deleted {
		return "pending"
	}
	// A successful DELETE is followed by readback. Uncertain outcomes retain all
	// local data/NIC claims until a later run confirms the exact subject is absent.
	_, err = admin.ReadOwned(ctx, op.Subject, op.OperationID)
	if !adminMissing(err) || store.RemoveExpiredRegistration(ctx, op) != nil {
		return "pending"
	}
	return "removed"
}

func adminMissing(err error) bool {
	var safe *AdminError
	return errors.As(err, &safe) && safe.Code == AdminNotFound && !safe.UnknownOutcome
}
