package app

import (
	"context"
	"log/slog"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/app/wiring"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/external/postgres"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/login"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/http/handlers"
	"github.com/jackc/pgx/v5/pgxpool"
)

// features holds the HTTP handler of each feature.

type features struct {
	registration *handler.RegistrationHandler
	login        *handler.LoginHandler
	sessions     *handler.NativeSessionHandler
	protected    *handler.Protected
	web          *handler.WebSessionHandler
	recovery     *handler.RecoveryHandler
}

// buildFeatures builds every feature with its dependencies.

func (a *App) buildFeatures(
	ctx context.Context, cfg Config, pool *pgxpool.Pool, store *postgres.Store,
) (features, error) {
	var f features

	identifiers, err := a.nicLogin(cfg, store)
	if err != nil {
		return f, err
	}

	h, closeRegistration, err := wiring.Registration(cfg.Registration, store, ctx)
	if err != nil {
		return f, err
	}
	a.onClose(closeRegistration)
	f.registration = h

	loginHandler, sessions, closeLogin, err := wiring.LoginWithSessions(cfg.Login, store, identifiers)
	if err != nil {
		return f, err
	}
	a.onClose(closeLogin)
	f.login, f.sessions = loginHandler, sessions

	protected, closeAuthorization, err := wiring.Authorization(cfg.Authorization, store)
	if err != nil {
		return f, err
	}
	a.onClose(closeAuthorization)
	f.protected = protected

	web, closeWeb, err := wiring.WebWithIdentifiers(
		ctx, cfg.Web, pool, store, identifiers, cfg.Recovery.FenceKey,
	)
	if err != nil {
		return f, err
	}
	a.onClose(closeWeb)
	f.web = web

	if err := wiring.Profile(ctx, pool, store, f.protected, f.web); err != nil {
		return f, err
	}

	closePhoto, err := wiring.Photo(cfg.Photo, store, f.protected, f.web)
	if err != nil {
		return f, err
	}
	a.onClose(closePhoto)

	closeChat, err := wiring.WebChat(cfg.WebChat, f.web)
	if err != nil {
		return f, err
	}

	a.onClose(closeChat)

	closeNotifications, err := wiring.WebNotifications(cfg.WebNotifications, f.web)
	if err != nil {
		return f, err
	}
	a.onClose(closeNotifications)

	recovery, closeRecovery, err := wiring.Recovery(
		ctx, cfg.Recovery, cfg.Registration, cfg.Web, pool, store,
	)
	if err != nil {
		return f, err
	}
	a.onClose(closeRecovery)
	f.recovery = recovery

	slog.Info("registration, login, web session, profile and recovery routes enabled with HTTPS")
	return f, nil
}

// nicLogin lets users log in with their NIC. Every feature must use the same Keycloak realm, or startup stops.

func (a *App) nicLogin(cfg Config, store *postgres.Store) (login.IdentifierResolver, error) {
	expectedIssuer := cfg.Registration.Admin.IssuerURL()
	if cfg.Login.Provider.Issuer != expectedIssuer || cfg.Web.Provider.Issuer != expectedIssuer {
		return nil, login.ErrUnavailable
	}

	resolver, closeIdentifiers, err := wiring.NICLogin(cfg.Registration, store)
	if err != nil {
		return nil, err
	}

	a.onClose(closeIdentifiers)
	return resolver, nil
}
