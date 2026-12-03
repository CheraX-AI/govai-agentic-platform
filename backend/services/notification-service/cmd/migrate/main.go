package main

import (
	"context"
	"fmt"
	"os"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/external/postgres"
)

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	fmt.Println("Notification database migrations applied or already current.")
}

func run() error {
	settings, enabled, err := config.LoadPostgres()
	if err != nil || !enabled {
		return postgres.ErrConfiguration
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	database, err := postgres.Open(ctx, settings)
	if err != nil {
		return err
	}
	defer database.Close()
	return database.Migrate(ctx)
}
