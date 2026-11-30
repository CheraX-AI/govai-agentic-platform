package wiring

import (
	"context"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/external/postgres"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/login"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/websession"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/http/handlers"
	"github.com/jackc/pgx/v5/pgxpool"
)

// Web builds the browser session handler.
func Web(
	ctx context.Context,
	c config.Web,
	pool *pgxpool.Pool,
	profiles *postgres.Store,
	fenceKeys ...[]byte,
) (*handler.WebSessionHandler, func(), error) {
	return webWithIdentifiers(ctx, c, pool, profiles, nil, fenceKeys...)
}

// WebWithIdentifiers connects browser login to identity and session stores.
func WebWithIdentifiers(
	ctx context.Context,
	c config.Web,
	pool *pgxpool.Pool,
	profiles *postgres.Store,
	resolver login.IdentifierResolver,
	fenceKeys ...[]byte,
) (*handler.WebSessionHandler, func(), error) {
	return webWithIdentifiers(ctx, c, pool, profiles, resolver, fenceKeys...)
}

func webWithIdentifiers(
	ctx context.Context,
	c config.Web,
	pool *pgxpool.Pool,
	profiles *postgres.Store,
	resolver login.IdentifierResolver,
	fenceKeys ...[]byte,
) (*handler.WebSessionHandler, func(), error) {
	if !c.Enabled ||
		profiles == nil ||
		!c.Provider.EnableRefresh ||
		postgres.WebSessionsReady(ctx, pool) != nil {
		return nil, nil, websession.ErrUnavailable
	}

	provider, err := webProvider(c)
	if err != nil {
		return nil, nil, websession.ErrUnavailable
	}

	fail := func() (*handler.WebSessionHandler, func(), error) {
		provider.Close()
		return nil, nil, websession.ErrUnavailable
	}
	l, err := login.NewService(provider, provider, profiles, resolver)
	if err != nil {
		return fail()
	}

	rotation, err := login.NewSessionService(provider, provider, profiles)
	if err != nil {
		return fail()
	}

	var store *postgres.WebSessionStore
	if c.NotificationIssuer == "" {
		store, err = postgres.NewWebSessionStore(pool, c.DataKey)
	} else {
		store, err = postgres.NewWebSessionStoreWithNotifications(
			pool, c.DataKey, c.NotificationIssuer,
		)
	}
	if err != nil {
		return fail()
	}

	bound, err := postgres.NewBoundWebSessionStore(store, c.Provider.Issuer, c.Provider.ClientID)
	if err != nil {
		return fail()
	}

	var sessionStore websession.Store = bound
	if len(fenceKeys) == 0 {
		var installed bool
		if pool.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM public.govai_auth_migrations WHERE version=6)").Scan(&installed) != nil ||

			installed {
			return fail()
		}
	}

	if len(fenceKeys) > 1 {
		return fail()
	}

	if len(fenceKeys) == 1 {
		if postgres.RecoveryReady(ctx, pool) != nil {
			return fail()
		}

		guarded, err := postgres.NewRecoveryWebStore(bound, fenceKeys[0])
		if err != nil {
			return fail()
		}

		sessionStore = guarded
	}

	service, err := websession.New(l, rotation, provider, profiles, sessionStore, c.Lifetime, c.IdleTimeout)
	if err != nil {
		return fail()
	}

	limiter, err := handler.NewLocalRegistrationLimiter(
		handler.RegistrationLimitConfig{
			Key:           c.RateKey,
			IPAttempts:    orDefault(c.Limits.Refresh, 60),
			EmailAttempts: 1,
			IPWindow:      time.Minute,
			EmailWindow:   time.Minute,
			MaxKeys:       4096,
			MaxConcurrent: 8,
		},
	)
	if err != nil {
		return fail()
	}

	h, err := handler.NewWebSessionHandler(service, limiter, c.Origin)
	if err != nil {
		return fail()
	}

	loginLimiter, err := handler.NewLocalRegistrationLimiter(
		handler.RegistrationLimitConfig{
			Key:           c.RateKey,
			IPAttempts:    orDefault(c.Limits.Login, 5),
			EmailAttempts: orDefault(c.Limits.Login, 5),
			IPWindow:      15 * time.Minute,
			EmailWindow:   15 * time.Minute,
			MaxKeys:       4096,
			MaxConcurrent: 8,
		},
	)
	if err != nil {
		return fail()
	}

	h.SetLoginLimiter(loginLimiter)
	return h, provider.Close, nil
}
