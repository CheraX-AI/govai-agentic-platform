package wiring

import (
	"context"
	"errors"
	"net/http"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/external/keycloak"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/external/postgres"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/registration"
	handler "github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/http/handlers"
	"github.com/jackc/pgx/v5/pgxpool"
)

// NotificationRecipient reuses auth's configured ownership-checked adapter.
// It never transfers Keycloak credentials to notification-service or changes users.

func NotificationRecipient(
	cfg config.Registration,
	pool *pgxpool.Pool,
	token string,
) (http.Handler, func(), error) {
	if !cfg.Enabled || pool == nil {
		return nil, nil, config.ErrRegistrationConfig
	}
	transport, err := newKeycloakTransport(cfg.CAFile)
	if err != nil {
		return nil, nil, err
	}
	admin, err := keycloak.NewRegistrationAdmin(cfg.Admin, &http.Client{Transport: transport})
	transport.CloseIdleConnections()
	if err != nil {
		return nil, nil, err
	}
	lookup := func(ctx context.Context, id, issuer, subject string) (string, error) {
		if issuer != cfg.Admin.IssuerURL() {
			return "", handler.ErrRecipientIneligible
		}
		operation, exists, err := postgres.NotificationRecipientOperation(
			ctx,
			pool,
			id,
			issuer,
			subject,
		)
		if err != nil {
			return "", err
		}
		if !exists {
			return "", handler.ErrRecipientIneligible
		}
		address, err := admin.RecoveryRecipient(ctx, subject, operation)
		if err != nil {
			var failure *registration.AdminError
			if errors.As(err, &failure) &&
				(failure.Code == registration.AdminInvalid ||
					failure.Code == registration.AdminOwnership ||
					failure.Code == registration.AdminNotFound) {
				return "", handler.ErrRecipientIneligible
			}
			return "", err
		}
		return address.Email(), nil
	}
	endpoint, err := handler.NewNotificationRecipientHandler(token, cfg.Admin.IssuerURL(), lookup)
	if err != nil {
		admin.Close()
		return nil, nil, err
	}
	return endpoint, admin.Close, nil
}
