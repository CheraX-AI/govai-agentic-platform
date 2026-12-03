package wiring

import (
	"crypto/x509"
	"os"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/config"
	handler "github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/http/handlers"
)

// Browser notifications reuse the existing session and CSRF authorization boundary.

func WebNotifications(c config.WebNotifications, h *handler.WebSessionHandler) (func(), error) {
	if !c.Enabled {
		return func() {}, nil
	}
	if h == nil {
		return nil, config.ErrWebNotifications
	}
	roots, err := x509.SystemCertPool()
	if err != nil {
		roots = x509.NewCertPool()
	}
	if c.CAFile != "" {
		data, err := os.ReadFile(c.CAFile)
		if err != nil || !roots.AppendCertsFromPEM(data) {
			return nil, config.ErrWebNotifications
		}
	}
	client, err := handler.NewNotificationClient(c.URL, roots)
	if err != nil {
		return nil, err
	}
	if err := h.EnableNotifications(client); err != nil {
		client.Close()
		return nil, err
	}
	return client.Close, nil
}
