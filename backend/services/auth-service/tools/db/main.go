// db explicitly checks or migrates the configured authentication database.

package main

import (
	"context"
	"fmt"
	"os"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/external/postgres"
)

func main() {
	if run() != nil {
		fmt.Fprintln(
			os.Stderr,
			"authentication database command failed; "+
				"check configuration, privileges and database availability",
		)
		os.Exit(1)
	}
}

func run() error {
	if len(os.Args) != 2 ||
		(os.Args[1] != "migrate-profile" &&
			os.Args[1] != "check-profile" &&
			os.Args[1] != "migrate" &&
			os.Args[1] != "migrate-registration-expiry" &&
			os.Args[1] != "check-registration-expiry" &&
			os.Args[1] != "check" &&
			os.Args[1] != "migrate-web" &&
			os.Args[1] != "check-web" &&
			os.Args[1] != "prune-web" &&
			os.Args[1] != "prune-web-jobs" &&
			os.Args[1] != "migrate-recovery" &&
			os.Args[1] != "migrate-outbox" &&
			os.Args[1] != "check-outbox" &&
			os.Args[1] != "status-notifications" &&
			os.Args[1] != "check-recovery") {
		return fmt.Errorf(
			"usage: go run ./tools/db " +
				"migrate-profile|check-profile|migrate|check|migrate-registration-expiry|check-registration-expiry|" +
				"migrate-web|check-web|prune-web|prune-web-jobs|" +
				"migrate-recovery|check-recovery|migrate-outbox|check-outbox|status-notifications",
		)
	}

	isMigration := os.Args[1] == "migrate-profile" || os.Args[1] == "migrate-outbox" || os.Args[1] == "migrate" ||
		os.Args[1] == "migrate-web" ||
		os.Args[1] == "migrate-recovery" ||
		os.Args[1] == "migrate-registration-expiry"
	isPrivileged := isMigration || os.Args[1] == "prune-web" || os.Args[1] == "prune-web-jobs"

	// Only privileged commands load the owner login; the API never reads .env.migrate.

	if isPrivileged && config.LoadLocalEnv(".env.migrate") != nil {
		return postgres.ErrStore
	}

	if config.LoadLocalEnv(".env") != nil {
		return postgres.ErrStore
	}

	dsn := os.Getenv("DATABASE_URL")
	if isPrivileged {
		dsn = os.Getenv("MIGRATION_DATABASE_URL")
	}

	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	p, err := postgres.Open(ctx, dsn)
	if err != nil {
		return err
	}

	defer p.Close()
	if os.Args[1] == "migrate-profile" {
		err = postgres.MigrateCitizenDetails(ctx, p)
	} else if os.Args[1] == "check-profile" {
		err = postgres.CitizenDetailsReady(ctx, p)
	} else if os.Args[1] == "migrate" {
		err = postgres.Migrate(ctx, p)
	} else if os.Args[1] == "migrate-registration-expiry" {
		err = postgres.MigrateRegistrationExpiry(ctx, p)
	} else if os.Args[1] == "check-registration-expiry" {
		err = postgres.RegistrationExpiryReady(ctx, p)
	} else if os.Args[1] == "migrate-web" {
		err = postgres.MigrateWebSessions(ctx, p)
	} else if os.Args[1] == "migrate-recovery" {
		err = postgres.MigrateRecoverySessions(ctx, p)
	} else if os.Args[1] == "migrate-outbox" {
		err = postgres.MigrateNotificationOutbox(ctx, p)
	} else if os.Args[1] == "check-outbox" {
		err = postgres.NotificationOutboxReady(ctx, p)
	} else if os.Args[1] == "status-notifications" {
		err = postgres.NotificationOutboxReady(ctx, p)
		if err == nil {
			var status postgres.NotificationCheckpointStatus
			status, err = postgres.NotificationPasswordStatus(ctx, p)
			if err == nil {
				fmt.Printf(
					"password checkpoints: prepared=%d uncertain=%d confirmed=%d cancelled=%d\n",
					status.Prepared,
					status.Uncertain,
					status.Confirmed,
					status.Cancelled,
				)
			}
		}
	} else if os.Args[1] == "check-recovery" {
		err = postgres.RecoveryReady(ctx, p)
	} else if os.Args[1] == "check-web" {
		err = postgres.WebSessionsReady(ctx, p)
	} else if os.Args[1] == "prune-web" {
		var count int64
		count, err = postgres.PruneWebSessions(ctx, p, 24*time.Hour, 500)
		if err == nil {
			fmt.Printf("expired web session records removed: %d\n", count)
		}
	} else if os.Args[1] == "prune-web-jobs" {
		var count int64
		count, err = postgres.PruneCompletedWebRevocations(ctx, p, 24*time.Hour, 500)
		if err == nil {
			fmt.Printf("completed web revocation records removed: %d\n", count)
		}
	} else {
		err = postgres.Ready(ctx, p)
	}

	if err != nil {
		return err
	}

	fmt.Println("authentication database " + os.Args[1] + " passed")
	return nil
}
