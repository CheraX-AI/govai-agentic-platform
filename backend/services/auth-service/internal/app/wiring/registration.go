// Package wiring composes real registration dependencies without modifying
// a realm or applying migrations. Expiry opt-in probes the provider capability.
package wiring

import (
	"context"
	"crypto/hmac"
	"log/slog"
	"net/http"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/external/keycloak"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/external/postgres"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/registration"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/http/handlers"
)

// Registration connects the handler, registration service and persistent stores.
func Registration(c config.Registration, store *postgres.Store, contexts ...context.Context) (*handler.RegistrationHandler, func(), error) {
	if store == nil ||
		len(c.FingerprintKey) != 32 ||
		len(c.RateKey) != 32 ||
		hmac.Equal(c.FingerprintKey, c.RateKey) {
		return nil, nil, config.ErrRegistrationConfig
	}

	transport, e := newKeycloakTransport(c.CAFile)
	if e != nil {
		return nil, nil, config.ErrRegistrationConfig
	}

	admin, e := keycloak.NewRegistrationAdmin(c.Admin, &http.Client{Transport: transport})
	if e != nil {
		transport.CloseIdleConnections()
		return nil, nil, config.ErrRegistrationConfig
	}

	fail := func() (*handler.RegistrationHandler, func(), error) {
		admin.Close()
		return nil, nil, config.ErrRegistrationConfig
	}
	service, e := registration.NewService(
		registration.ServiceConfig{
			Issuer:            c.Admin.IssuerURL(),
			FingerprintKey:    c.FingerprintKey,
			Timeout:           25 * time.Second,
			EmailRetryBackoff: time.Minute,
			MaxEmailAttempts:  3,
		},
		observedAdmin{admin},
		store,
		store,
	)
	if e != nil {
		return fail()
	}

	limiter, e := handler.NewLocalRegistrationLimiter(
		handler.RegistrationLimitConfig{
			Key:           c.RateKey,
			IPAttempts:    orDefault(c.Limits.RegistrationIP, 5),
			EmailAttempts: orDefault(c.Limits.RegistrationEmail, 3),
			IPWindow:      15 * time.Minute,
			EmailWindow:   time.Hour,
			MaxKeys:       4096,
			MaxConcurrent: 4,
		},
	)
	if e != nil {
		return fail()
	}

	h, e := handler.NewRegistrationHandler(
		service,
		limiter,
		handler.RegistrationHTTPConfig{Timeout: 28 * time.Second, UnavailableRetryAfter: 30 * time.Second},
	)
	if e != nil {
		return fail()
	}

	// Without the Keycloak expiry extension, unverified sign-ups are kept.
	if !c.ExpiryEnabled {
		return h, admin.Close, nil
	}
	if !admin.SupportsSafeExpiry() {
		slog.Error("registration expiry unavailable: atomic verified-account protection required")
		return fail()
	}
	if len(contexts) != 1 || contexts[0] == nil || store.RegistrationExpiryReady(contexts[0]) != nil {
		return fail()
	}
	probe, stopProbe := context.WithTimeout(contexts[0], 10*time.Second)
	probeErr := admin.CheckExpirySupport(probe)
	stopProbe()
	if probeErr != nil {
		observeAdmin("expiry_capability", probeErr)
		return fail()
	}
	ctx, cancel := context.WithCancel(contexts[0])
	done := make(chan struct{})
	go func() {
		defer close(done)
		tick := time.NewTicker(30 * time.Second)
		defer tick.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-tick.C:
			}
			work, stop := context.WithTimeout(ctx, 30*time.Second)
			result, err := registration.ExpireRegistrations(work, store, observedExpiryAdmin{admin}, c.Admin.BaseURL+"/realms/"+c.Admin.Realm, time.Now())
			stop()
			if ctx.Err() != nil {
				return
			}
			if err != nil {
				slog.Warn("registration expiry worker unavailable")
				continue
			}
			if result.Removed+result.Preserved+result.Pending > 0 {
				slog.Info("registration expiry scan", "removed", result.Removed, "preserved", result.Preserved, "pending", result.Pending)
			}
		}
	}()
	return h, func() { cancel(); <-done; admin.Close() }, nil
}

// Keep cleanup dependency diagnostics fixed and free of user identifiers.
type observedExpiryAdmin struct{ registration.ExpiryAdmin }

func (a observedExpiryAdmin) ReadOwned(ctx context.Context, subject, op string) (registration.Identity, error) {
	u, err := a.ExpiryAdmin.ReadOwned(ctx, subject, op)
	observeAdmin("expiry_read", err)
	return u, err
}
func (a observedExpiryAdmin) DeleteUnverifiedOwned(ctx context.Context, subject, op string) (bool, error) {
	ok, err := a.ExpiryAdmin.DeleteUnverifiedOwned(ctx, subject, op)
	observeAdmin("expiry_delete", err)
	return ok, err
}
