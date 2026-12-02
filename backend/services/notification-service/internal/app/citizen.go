package app

import (
	"crypto/tls"
	"crypto/x509"
	"net/http"
	"os"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/authn"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/handlers"
	"github.com/gin-gonic/gin"
)

// Mount only after storage is ready; JWT ownership is still checked on every request.

func mountCitizenAPI(
	router *gin.Engine, settings config.CitizenAPI, runtime *processingRuntime,
) (func(), error) {
	if !settings.Enabled {
		return func() {}, nil
	}
	if runtime == nil {
		return nil, config.ErrConfig
	}
	roots, err := x509.SystemCertPool()
	if err != nil {
		roots = x509.NewCertPool()
	}
	if settings.CAFile != "" {
		data, err := os.ReadFile(settings.CAFile)
		if err != nil || !roots.AppendCertsFromPEM(data) {
			return nil, config.ErrConfig
		}
	}
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.Proxy = nil
	transport.TLSClientConfig = &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: roots}
	verifier, err := authn.New(settings.Tokens, &http.Client{Transport: transport})
	if err != nil {
		return nil, config.ErrConfig
	}
	if err := handlers.RegisterCitizenRoutes(
		router, verifier, runtime.database, runtime.database,
	); err != nil {
		verifier.Close()
		return nil, err
	}
	return verifier.Close, nil
}
