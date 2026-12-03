package app

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"time"
)

// Run serves requests until ctx is canceled, then lets active requests finish.
func (a *App) Run(ctx context.Context) error {
	stopNotifications := a.startNotificationWorkers(ctx)
	defer stopNotifications()

	serverErrors := make(chan error, 1)
	go func() {
		slog.Info("starting HTTPS server", "port", a.port)
		serverErrors <- a.server.ListenAndServeTLS("", "")
	}()

	select {
	case err := <-serverErrors:
		if errors.Is(err, http.ErrServerClosed) {
			return nil
		}

		return err
	case <-ctx.Done():
	}

	slog.Info("shutting down HTTP server")
	shutdownCtx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	if err := a.server.Shutdown(shutdownCtx); err != nil {
		_ = a.server.Close()
		return err
	}

	if err := <-serverErrors; !errors.Is(err, http.ErrServerClosed) {
		return err
	}

	slog.Info("HTTP server stopped")
	return nil
}
