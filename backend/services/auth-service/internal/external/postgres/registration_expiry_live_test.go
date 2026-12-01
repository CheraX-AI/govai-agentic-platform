package postgres

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/external/keycloak"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/registration"
)

// The isolated Keycloak harness creates this short-lived credential fixture.
// Both the realm and database are disposable; live GovAI realms are rejected.
func TestRegistrationExpiryProviderLive(t *testing.T) {
	path := os.Getenv("GOVAI_EXPIRY_LIVE_FIXTURE")
	if path == "" {
		t.Skip("opt-in: isolated registration-expiry Keycloak harness required")
	}
	var fixture struct{ BaseURL, Realm, ClientID, ClientSecret, CAFile, Subject string }
	body, err := os.ReadFile(path)
	if err != nil || json.Unmarshal(body, &fixture) != nil {
		t.Fatal("isolated expiry fixture unavailable")
	}
	u, err := url.Parse(fixture.BaseURL)
	if err != nil || u.Scheme != "https" || (u.Hostname() != "localhost" && u.Hostname() != "127.0.0.1") || u.Port() != "49543" || !strings.HasPrefix(fixture.Realm, "govai-expiry-atomic-") {
		t.Fatal("live realm rejected")
	}
	cert, err := os.ReadFile(fixture.CAFile)
	if err != nil {
		t.Fatal("test certificate unavailable")
	}
	roots := x509.NewCertPool()
	if !roots.AppendCertsFromPEM(cert) {
		t.Fatal("invalid test certificate")
	}
	provider, err := keycloak.NewRegistrationAdmin(keycloak.RegistrationConfig{
		ConditionalExpiry: true, BaseURL: fixture.BaseURL, Realm: fixture.Realm, ClientID: fixture.ClientID, ClientSecret: fixture.ClientSecret,
		RegistrationGroupPath: "/expiry-test", VerificationClientID: "expiry-verification", VerificationRedirect: "https://localhost:5173/login",
		VerificationLifespan: 15 * time.Minute, CallTimeout: 5 * time.Second, MaxResponseBytes: 64 << 10, TokenSkew: 5 * time.Second,
	}, &http.Client{Transport: &http.Transport{TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: roots}}})
	if err != nil {
		t.Fatal("provider configuration rejected")
	}
	defer provider.Close()
	ctx := context.Background()
	if provider.CheckExpirySupport(ctx) != nil {
		t.Fatal("transactional capability unavailable")
	}
	s, _, owner := testDatabase(t)
	if MigrateRegistrationExpiry(ctx, owner) != nil {
		t.Fatal("isolated expiry migration failed")
	}
	r := testReservation("200012345674", "12345678-1234-1234-1234-123456789014")
	r.Issuer = fixture.BaseURL + "/realms/" + fixture.Realm
	r.OperationID = "backend-cleanup"
	ss, err := s.Reserve(ctx, r)
	if err != nil {
		t.Fatal(err)
	}
	advance(t, ss, registration.Creating, "")
	advance(t, ss, registration.SubjectRecorded, fixture.Subject)
	if s.Persist(ctx, registration.ProfileRecord{OperationID: r.OperationID, Issuer: r.Issuer, Subject: fixture.Subject, Data: r.Pending}) != nil {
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
		t.Fatal("email checkpoint failed")
	}
	op = ss.Snapshot()
	op.Phase = registration.Completed
	op.Revision++
	op.EmailState = "request_accepted"
	if ss.Save(ctx, op) != nil {
		t.Fatal("email acceptance failed")
	}
	closeSession(t, ss)
	// Advance only disposable test-row timestamps; service data and clocks stay unchanged.
	if _, err := owner.Exec(ctx, "UPDATE auth.registration_expirations SET deadline=clock_timestamp()-interval '1 second' WHERE operation_id=$1", r.OperationID); err != nil {
		t.Fatal(err)
	}
	result, err := registration.ExpireRegistrations(ctx, s, provider, r.Issuer, time.Now())
	if err != nil || result.Removed != 1 {
		t.Fatal("provider/database cleanup failed")
	}
	_, err = provider.ReadOwned(ctx, fixture.Subject, r.OperationID)
	var safe *registration.AdminError
	if !errors.As(err, &safe) || safe.Code != registration.AdminNotFound {
		t.Fatal("Keycloak deletion not confirmed")
	}
	if _, err = s.Open(ctx, r.Issuer, r.Key); !errors.Is(err, registration.ErrOperationMissing) {
		t.Fatal("local registration remained")
	}
	r.Key = "22345678-1234-1234-1234-123456789014"
	r.OperationID = id()
	replacement, err := s.Reserve(ctx, r)
	if err != nil {
		t.Fatal("same NIC could not be registered again")
	}
	closeSession(t, replacement)
}
