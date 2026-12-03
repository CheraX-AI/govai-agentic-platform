package app

import (
	"context"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/delivery"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/emailworker"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/external/postgres"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/notifications"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/recipient"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/templates"
)

type processingRuntime struct {
	database  *postgres.Database
	processor *notifications.Processor
	email     *emailworker.Worker
	resolver  *recipient.Auth
}

func prepareProcessing(ctx context.Context) (*processingRuntime, error) {
	settings, err := config.LoadProcessing()
	if err != nil || !settings.Enabled {
		return nil, err
	}
	db, err := postgres.Open(ctx, settings.Database)
	if err != nil {
		return nil, err
	}
	runtime := &processingRuntime{database: db}
	success := false
	defer func() {
		if !success {
			runtime.close()
		}
	}()
	if err := db.Ready(ctx); err != nil {
		return nil, err
	}
	renderer, err := templates.New(settings.Issuer)
	if err != nil {
		return nil, err
	}
	runtime.processor, err = notifications.New(settings.Issuer, db, renderer)
	if err != nil {
		return nil, err
	}
	if settings.EmailEnabled {
		runtime.resolver, err = recipient.New(settings.Recipient)
		if err != nil {
			return nil, err
		}
		sender, err := delivery.New(settings.SMTP)
		if err != nil {
			return nil, err
		}
		runtime.email, err = emailworker.New(db, runtime.resolver, sender, renderer)
		if err != nil {
			return nil, err
		}
	}
	success = true
	return runtime, nil
}

func (r *processingRuntime) close() {
	if r.resolver != nil {
		r.resolver.Close()
	}
	if r.database != nil {
		r.database.Close()
	}
}
