package app

import (
	"context"
	"net/http/httptest"
	"testing"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/authn"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/external/postgres"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/handlers"
)

// Runtime mounting must retain the same JWT boundary tested by the citizen handlers.

func TestRuntimeMountsAuthenticatedCitizenAPI(t *testing.T) {
	settings := config.CitizenAPI{Tokens: authn.Config{
		Issuer: "https://synthetic.test/realms/govai", Audience: "govai-api",
		Clients: []string{"govai-web"},
	}}
	router := handlers.Routes(func() bool { return true }, func(context.Context) bool { return true })
	if _, err := mountCitizenAPI(router, settings, nil); err == nil {
		t.Fatal("API mounted without runtime storage")
	}

	// Empty storage is intentional: unauthorized requests must never reach SQL.

	runtime := &processingRuntime{database: &postgres.Database{}}
	closeAPI, err := mountCitizenAPI(router, settings, runtime)
	if err != nil {
		t.Fatal(err)
	}
	defer closeAPI()
	req := httptest.NewRequest("GET", "https://notification.test/api/notifications", nil)
	response := httptest.NewRecorder()
	router.ServeHTTP(response, req)
	if response.Code != 401 {
		t.Fatalf("route missing or authentication bypassed: %d", response.Code)
	}
}
