package postgres

import (
	"context"
	"errors"
	"testing"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/registration"
)

// Opt-in database test: testDatabase creates a disposable database, never runs
// against service data. Enable only with the existing local GOVAI_DB_TEST setup.
func TestPostgresRegistrationExpiry(t *testing.T) {
	s, _, owner := testDatabase(t)
	ctx := context.Background()
	legacy := testReservation("200012345670", "12345678-1234-1234-1234-123456789010")
	legacySession, err := s.Reserve(ctx, legacy)
	if err != nil {
		t.Fatal(err)
	}
	closeSession(t, legacySession)
	if MigrateRegistrationExpiry(ctx, owner) != nil || MigrateRegistrationExpiry(ctx, owner) != nil || RegistrationExpiryReady(ctx, s.pool) != nil {
		t.Fatal("migration/readiness failed")
	}
	var count int
	if owner.QueryRow(ctx, "SELECT count(*) FROM auth.registration_expirations WHERE operation_id=$1", legacy.OperationID).Scan(&count) != nil || count != 0 {
		t.Fatal("legacy registration enrolled")
	}

	complete := func(nic, key, subject string) registration.Operation {
		t.Helper()
		r := testReservation(nic, key)
		ss, err := s.Reserve(ctx, r)
		if err != nil {
			t.Fatal(err)
		}
		defer closeSession(t, ss)
		advance(t, ss, registration.Creating, "")
		advance(t, ss, registration.SubjectRecorded, subject)
		if s.Persist(ctx, registration.ProfileRecord{OperationID: r.OperationID, Issuer: r.Issuer, Subject: subject, Data: r.Pending}) != nil {
			t.Fatal("profile persistence failed")
		}
		advance(t, ss, registration.ProfileReady, "")
		advance(t, ss, registration.Enabling, "")
		advance(t, ss, registration.Enabled, "")
		op := ss.Snapshot()
		op.Phase = registration.EmailSending
		op.Revision++
		op.EmailAttempts++
		if ss.Save(ctx, op) != nil {
			t.Fatal("email intent failed")
		}
		op = ss.Snapshot()
		op.Phase = registration.Completed
		op.Revision++
		op.EmailState = "request_accepted"
		if ss.Save(ctx, op) != nil {
			t.Fatal("email acceptance failed")
		}
		return ss.Snapshot()
	}
	op := complete("200012345671", "12345678-1234-1234-1234-123456789011", "synthetic-expiry-subject")
	c, err := s.ExpiryState(ctx, op)
	if err != nil || c.Stage != "pending" || !c.Deadline.After(c.QuarantinedAt) {
		t.Fatal("expiry enrollment failed")
	}
	var window bool
	if owner.QueryRow(ctx, `SELECT deadline BETWEEN clock_timestamp()+interval '14 minutes' AND clock_timestamp()+interval '16 minutes'
 FROM auth.registration_expirations WHERE operation_id=$1`, op.OperationID).Scan(&window) != nil || !window {
		t.Fatal("15 minute window missing")
	}
	if s.ExpiryCheckpoint(ctx, op, "quarantined") == nil {
		t.Fatal("early expiry permitted")
	}
	if _, err := owner.Exec(ctx, "UPDATE auth.registration_expirations SET deadline=clock_timestamp()-interval '1 second' WHERE operation_id=$1", op.OperationID); err != nil {
		t.Fatal(err)
	}
	if s.ExpiryCheckpoint(ctx, op, "quarantined") != nil {
		t.Fatal("quarantine failed")
	}
	if s.ExpiryCheckpoint(ctx, op, "deleting") != nil {
		t.Fatal("delete checkpoint failed")
	}
	wrong := op
	wrong.Revision++
	if s.RemoveExpiredRegistration(ctx, wrong) == nil {
		t.Fatal("stale revision removed registration")
	}
	if s.RemoveExpiredRegistration(ctx, op) != nil {
		t.Fatal("expired profile/NIC removal failed")
	}
	if _, err := s.Open(ctx, op.Issuer, op.Key); !errors.Is(err, registration.ErrOperationMissing) {
		t.Fatal("journal not removed")
	}
	if _, err := s.Reserve(ctx, testReservation("200012345672", op.Key)); !errors.Is(err, registration.ErrRequestConflict) {
		t.Fatal("expired key replay accepted")
	}
	replacement, err := s.Reserve(ctx, testReservation("200012345671", "22345678-1234-1234-1234-123456789011"))
	if err != nil {
		t.Fatal("NIC not released")
	}
	closeSession(t, replacement)
	if _, err := s.pool.Exec(ctx, "DELETE FROM auth.citizen_profiles WHERE false"); err == nil {
		t.Fatal("runtime has broad delete access")
	}

	verified := complete("200012345673", "12345678-1234-1234-1234-123456789013", "synthetic-verified-subject")
	if _, err := owner.Exec(ctx, "UPDATE auth.registration_expirations SET deadline=clock_timestamp()-interval '1 second' WHERE operation_id=$1", verified.OperationID); err != nil {
		t.Fatal(err)
	}
	if s.ExpiryCheckpoint(ctx, verified, "verified") != nil {
		t.Fatal("verification checkpoint failed")
	}
	if s.ExpiryCheckpoint(ctx, verified, "quarantined") == nil || s.RemoveExpiredRegistration(ctx, verified) == nil {
		t.Fatal("verified registration removable")
	}
}
