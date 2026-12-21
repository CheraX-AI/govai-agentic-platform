package wiring

import (
	"context"
	"errors"
	"net/http"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/external/postgres"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/profile"
	handler "github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/http/handlers"
)

// CitizenDetails serves a citizen's Profile page address and registered mobile to core-service by form field name.
func CitizenDetails(store *postgres.Store, token string) (http.Handler, error) {
	if store == nil {
		return nil, errors.New("citizen details need the store")
	}

	lookup := func(ctx context.Context, issuer, subject string) (map[string]string, error) {
		// The registered mobile proves the citizen exists; no registration means nothing to share
		registered, err := store.RegisteredProfile(ctx, issuer, subject)
		if errors.Is(err, profile.ErrNotFound) {
			return nil, handler.ErrDetailsNotFound
		}

		if err != nil {
			return nil, err
		}

		fields := map[string]string{}
		put(fields, "mobile_number", registered.MobileNumber)

		// The Profile page address is optional; its city is the district the forms ask for
		details, err := store.CitizenDetails(ctx, issuer, subject)
		if err != nil && !errors.Is(err, profile.ErrNotFound) {
			return nil, err
		}

		if err == nil {
			put(fields, "address_line_1", details.Fields.Address.Line1)
			put(fields, "address_line_2", details.Fields.Address.Line2)
			put(fields, "district", details.Fields.Address.City)
		}

		return fields, nil
	}

	return handler.NewCitizenDetailsHandler(token, lookup)
}

// put keeps only values the citizen actually saved.
func put(fields map[string]string, name, value string) {
	if value != "" {
		fields[name] = value
	}
}
