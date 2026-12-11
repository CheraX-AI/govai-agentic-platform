package registration

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"
)

type expiryFixture struct {
	*testDB
	candidate                                                 ExpiryCandidate
	op                                                        Operation
	missing, failDelete, failRemove, failRead, verifyOnDelete bool
}

func (f *expiryFixture) SupportsSafeExpiry() bool { return true }

type unsafeExpiryAdmin struct{ *expiryFixture }

func (unsafeExpiryAdmin) SupportsSafeExpiry() bool { return false }

func TestRegistrationExpiryRequiresAtomicProvider(t *testing.T) {
	f := newExpiryFixture(t)
	f.now = f.candidate.Deadline.Add(time.Hour)
	_, err := ExpireRegistrations(context.Background(), f, unsafeExpiryAdmin{f}, f.op.Issuer, f.now)
	if err == nil || f.candidate.Stage != "pending" || !f.users[f.op.Subject].Enabled || len(f.claims) != 1 {
		t.Fatal("unsafe provider was allowed to mutate registration")
	}
}

func newExpiryFixture(t *testing.T) *expiryFixture {
	t.Helper()
	d := newDB()
	s := service(t, d)
	key := "12345678-1234-1234-1234-123456789012"
	if _, err := s.Register(context.Background(), key, requestJSON("200012345678", "synthetic@example.test", "test-password")); err != nil {
		t.Fatal(err)
	}
	op := d.ops[key]
	return &expiryFixture{testDB: d, op: op, candidate: ExpiryCandidate{Issuer: op.Issuer, Key: key, OperationID: op.OperationID, Deadline: d.now.Add(15 * time.Minute), Stage: "pending"}}
}

func (f *expiryFixture) ExpiryCandidates(context.Context, string, int) ([]ExpiryCandidate, error) {
	return []ExpiryCandidate{f.candidate}, nil
}
func (f *expiryFixture) ExpiryState(context.Context, Operation) (ExpiryCandidate, error) {
	return f.candidate, nil
}
func (f *expiryFixture) ExpiryCheckpoint(_ context.Context, _ Operation, stage string) error {
	if stage == "touch" {
		return nil
	}
	f.candidate.Stage = stage
	if stage == "quarantined" {
		f.candidate.QuarantinedAt = f.now
	}
	return nil
}
func (f *expiryFixture) RemoveExpiredRegistration(_ context.Context, op Operation) error {
	if f.failRemove {
		return errors.New("synthetic database failure")
	}
	if !f.missing || f.candidate.Stage != "deleting" {
		return errors.New("unsafe local removal")
	}
	delete(f.claims, op.Pending.NIC.NormalizedNumber())
	delete(f.profiles, op.Issuer+"|"+op.Subject)
	delete(f.ops, op.Key)
	f.candidate.Stage = "expired"
	return nil
}
func (f *expiryFixture) ReadOwned(ctx context.Context, subject, operation string) (Identity, error) {
	if f.failRead {
		return Identity{}, &AdminError{Code: AdminUpstream}
	}
	if f.missing {
		return Identity{}, &AdminError{Code: AdminNotFound}
	}
	return (testAdmin{f.testDB}).ReadOwned(ctx, subject, operation)
}
func (f *expiryFixture) DeleteUnverifiedOwned(_ context.Context, subject, operation string) (bool, error) {
	if f.failDelete {
		return false, &AdminError{Code: AdminAmbiguous, UnknownOutcome: true}
	}
	u := f.users[subject]
	if f.verifyOnDelete {
		u.EmailVerified = true
		f.users[subject] = u
	}
	if f.owners[subject] != operation || u.EmailVerified {
		return false, nil
	}
	f.missing = true
	delete(f.users, subject)
	return true, nil
}
func (f *expiryFixture) run(t *testing.T) ExpiryResult {
	t.Helper()
	r, err := ExpireRegistrations(context.Background(), f, f, f.op.Issuer, f.now)
	if err != nil {
		t.Fatal(err)
	}
	return r
}

func TestRegistrationExpiryDeadlineAndReregistration(t *testing.T) {
	f := newExpiryFixture(t)
	f.now = f.candidate.Deadline.Add(-time.Second)
	if r := f.run(t); r.Removed != 0 || f.candidate.Stage != "pending" {
		t.Fatal("early cleanup")
	}
	f.now = f.candidate.Deadline
	if r := f.run(t); r.Removed != 1 || len(f.claims) != 0 || len(f.profiles) != 0 {
		t.Fatal("expiry did not release local identity")
	}
	_, err := service(t, f.testDB).Register(context.Background(), "22345678-1234-1234-1234-123456789012", requestJSON("200012345678", "synthetic@example.test", "new-test-password"))
	if err != nil {
		t.Fatal("fresh registration blocked", err)
	}
}

func TestRegistrationExpiryPreservesVerifiedAndLateVerification(t *testing.T) {
	for _, late := range []bool{false, true} {
		t.Run(map[bool]string{false: "already-verified", true: "verified-during-quarantine"}[late], func(t *testing.T) {
			f := newExpiryFixture(t)
			f.now = f.candidate.Deadline
			if late {
				f.candidate.Stage = "quarantined"
				f.candidate.QuarantinedAt = f.now
			}
			u := f.users[f.op.Subject]
			u.EmailVerified = true
			f.users[f.op.Subject] = u
			if r := f.run(t); r.Preserved != 1 || f.missing || !f.users[f.op.Subject].Enabled || len(f.profiles) != 1 {
				t.Fatal("verified account changed")
			}
		})
	}
}

func TestRegistrationExpiryFailuresKeepNICReserved(t *testing.T) {
	for _, failure := range []string{"provider-read", "provider-delete", "local-commit", "verify-before-delete", "ownership", "admin-disabled", "missing-before-intent"} {
		t.Run(failure, func(t *testing.T) {
			f := newExpiryFixture(t)
			f.now = f.candidate.Deadline
			switch failure {
			case "missing-before-intent":
				f.missing = true
			case "admin-disabled":
				u := f.users[f.op.Subject]
				u.Enabled = false
				f.users[f.op.Subject] = u
			case "provider-read":
				f.failRead = true
			case "provider-delete":
				f.failDelete = true
			case "local-commit":
				f.failRemove = true
			case "verify-before-delete":
				f.verifyOnDelete = true
			case "ownership":
				f.owners[f.op.Subject] = "unrelated"
			}
			if r := f.run(t); r.Removed != 0 || len(f.claims) != 1 {
				t.Fatal("uncertain failure released NIC")
			}
			if failure == "local-commit" {
				f.failRemove = false
				if r := f.run(t); r.Removed != 1 {
					t.Fatal("lost local commit not recovered")
				}
			}
			if failure == "verify-before-delete" {
				if r := f.run(t); r.Preserved != 1 || !f.users[f.op.Subject].Enabled {
					t.Fatal("last-check verification not preserved")
				}
			}
		})
	}
}

func TestRegistrationExpirySkipsAmbiguousAndOtherIssuer(t *testing.T) {
	f := newExpiryFixture(t)
	f.now = f.candidate.Deadline
	f.candidate.Issuer = "https://other.example.test/realms/GovAI"
	f.run(t)
	if !f.users[f.op.Subject].Enabled {
		t.Fatal("foreign issuer changed")
	}
	f.candidate.Issuer = f.op.Issuer
	op := f.ops[f.op.Key]
	op.Phase = EmailSending
	op.EmailState = ""
	f.ops[f.op.Key] = op
	f.run(t)
	if !f.users[f.op.Subject].Enabled {
		t.Fatal("ambiguous operation changed")
	}
	if _, err := ExpireRegistrations(context.Background(), nil, f, f.op.Issuer, f.now); err == nil || strings.Contains(err.Error(), f.op.Subject) {
		t.Fatal("invalid cleanup configuration")
	}
}
