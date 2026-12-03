package app

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"sync"
	"time"

	contract "github.com/CheraX-AI/govai-agentic-platform/backend/pkg/notificationcontract"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/emailworker"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/handlers"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/messaging"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/notifications"
	"github.com/gin-gonic/gin"
)

// Run owns HTTP and broker lifecycles, draining both before returning.

func Run(ctx context.Context, settings config.Config) error {
	runtime, err := prepareProcessing(ctx)
	if err != nil {
		return err
	}
	var processor *notifications.Processor
	if runtime != nil {
		defer runtime.close()
		processor = runtime.processor
	}
	broker, err := messaging.New(messaging.Settings{
		URL:              settings.BrokerURL,
		CAFile:           settings.BrokerCA,
		SecurityPrefetch: settings.SecurityPrefetch,
		NormalPrefetch:   settings.NormalPrefetch,
		Processor:        processor,
	}, slog.Default())
	if err != nil {
		return err
	}
	citizen, err := config.LoadCitizenAPI(runtime != nil)
	if err != nil {
		return err
	}
	ctx, cancel := context.WithCancel(ctx)
	var emailWorkers sync.WaitGroup
	if runtime != nil {
		emailWorkers.Add(1)
		go func() {
			defer emailWorkers.Done()
			emailworker.DispatchFailures(ctx, runtime.database, broker)
		}()
	}
	if runtime != nil && runtime.email != nil {
		for _, lane := range []contract.Priority{contract.High, contract.Normal} {
			emailWorkers.Add(1)
			go func(priority contract.Priority) {
				defer emailWorkers.Done()
				runtime.email.Run(ctx, priority)
			}(lane)
		}
	}
	brokerDone := make(chan struct{})
	go func() {
		defer close(brokerDone)
		broker.Run(ctx)
	}()
	defer func() {
		cancel()
		<-brokerDone
		emailWorkers.Wait()
	}()
	gin.SetMode(gin.ReleaseMode)
	router := handlers.Routes(broker.Connected)
	if runtime != nil {
		router = handlers.Routes(broker.Connected, handlers.Runtime{
			Enabled: true,
			Ready: func(ctx context.Context) bool {
				return broker.ProcessingReady() && runtime.database.Ready(ctx) == nil
			},
		})
	}

	closeAPI, err := mountCitizenAPI(router, citizen, runtime)
	if err != nil {
		return err
	}
	defer closeAPI()

	server := &http.Server{
		Addr:              settings.Address,
		Handler:           router,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       10 * time.Second,
		WriteTimeout:      10 * time.Second,
		IdleTimeout:       60 * time.Second,
		MaxHeaderBytes:    16 << 10,
	}
	serverDone := make(chan error, 1)
	go func() {
		slog.Info("notification service starting", "processing_enabled", runtime != nil)
		if citizen.Certificate != "" {
			serverDone <- server.ListenAndServeTLS(citizen.Certificate, citizen.Key)
		} else {
			serverDone <- server.ListenAndServe()
		}
	}()

	select {
	case err = <-serverDone:
		return err
	case <-ctx.Done():
	}
	shutdown, stop := context.WithTimeout(context.Background(), 10*time.Second)
	defer stop()
	if err = server.Shutdown(shutdown); err != nil {
		_ = server.Close()
		return err
	}
	err = <-serverDone
	if errors.Is(err, http.ErrServerClosed) {
		return nil
	}
	return err
}
