package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/authn"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/agentaccess"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/authdetails"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/chat"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/database"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/drafts"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/history"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/httpapi"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile/agentclient"
	profilehttp "github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile/httpapi"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile/pgstore"
	"github.com/gin-gonic/gin"
	"github.com/joho/godotenv"
)

func main() {
	if run() != nil {
		slog.Error("core server stopped; check configuration and availability")
		os.Exit(1)
	}
}

func run() error {
	// Read local configuration before creating service clients.
	if _, err := os.Stat(".env"); err == nil {
		if godotenv.Load(".env") != nil {
			return config.ErrConfig
		}
	} else if !os.IsNotExist(err) {
		return config.ErrConfig
	}

	c, err := config.Load()
	if err != nil {
		return err
	}

	certificate, err := tls.LoadX509KeyPair(c.Certificate, c.Key)
	if err != nil {
		return config.ErrConfig
	}

	// Verify citizen access tokens against the trusted issuer.
	transport, err := trustedTransport(c.CAFile)
	if err != nil {
		return err
	}

	defer transport.CloseIdleConnections()
	verifier, err := authn.New(
		authn.Config{Issuer: c.Issuer, Audience: c.Audience, Clients: c.Clients},
		&http.Client{Transport: transport},
	)
	if err != nil {
		return config.ErrConfig
	}

	defer verifier.Close()

	// core's database stays for its own features (agent-service owns conversations):
	// refuse to start without a migrated database and a least-privileged runtime login.
	startup, cancelStartup := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancelStartup()
	pool, err := database.Open(startup, c.DatabaseURL)
	if err != nil {
		return err
	}

	defer pool.Close()
	if err := database.Ready(startup, pool); err != nil {
		return err
	}

	gin.SetMode(gin.ReleaseMode)
	agentConfig, err := config.LoadAgent(c.RequestTimeout)
	if err != nil {
		return err
	}

	agentTransport, err := trustedTransport(agentConfig.CAFile)
	if err != nil {
		return err
	}

	defer agentTransport.CloseIdleConnections()
	// One agent connection per chat that may run at the same time.
	agentConfig.HTTP.MaxConns = c.MaxConcurrent
	agent, err := chat.NewHTTP(agentConfig.HTTP, &http.Client{Transport: agentTransport})
	if err != nil {
		return config.ErrConfig
	}

	defer agent.Close()

	// Saved chats use the same agent host and token; without a conversations URL the routes stay off
	var saved history.Agent
	if agentConfig.History != nil {
		historyAgent, err := history.NewHTTP(*agentConfig.History, &http.Client{Transport: agentTransport})
		if err != nil {
			return config.ErrConfig
		}

		defer historyAgent.Close()
		saved = historyAgent
	} else {
		slog.Warn("conversation history routes are off: KNOWLEDGE_AGENT_URL does not end in /api/v1/chat")
	}

	// Document extraction is off unless configured; its routes stay unmounted then
	profileConfig, err := profile.LoadConfig()
	if err != nil {
		return err
	}

	accessConfig, err := agentaccess.LoadConfig()
	if err != nil {
		return err
	}

	var profileRoutes httpapi.ProfileRoutes
	var profileReader profileSource
	var profileHandler *profilehttp.Handler
	var runner *profile.Runner
	if profileConfig.Enabled {
		if agentConfig.ExtractionURL == "" {
			return config.ErrConfig
		}

		store := pgstore.New(pool)
		service, err := profile.NewService(profileConfig, store, store, profileConfig.Ring, time.Now)
		if err != nil {
			return config.ErrConfig
		}

		// The agent's profile also holds what the citizen saved on the Profile page, read from auth-service
		profiles, err := withAuthDetails(service)
		if err != nil {
			return config.ErrConfig
		}

		profileReader = profiles
		profileHandler = profilehttp.New(profiles, profileConfig.MaxImageBytes)
		profileRoutes = profileHandler

		extractor, err := agentclient.New(agentclient.Config{
			URL:         agentConfig.ExtractionURL,
			AuthMode:    agentConfig.HTTP.AuthMode,
			BearerToken: agentConfig.HTTP.BearerToken,
			Timeout:     profileConfig.AgentTimeout,
		}, &http.Client{Transport: agentTransport})
		if err != nil {
			return config.ErrConfig
		}

		runner, err = profile.NewRunner(profileConfig, store, extractor, profileConfig.Ring, time.Now, slog.Default())
		if err != nil {
			return config.ErrConfig
		}
	} else {
		slog.Info("document extraction is off")
	}

	// Agent access mints chat tickets and serves /internal/v1 to mcp-tool-service; it needs the extraction key ring
	settings := httpapi.Settings{
		Origins:       c.Origins,
		Timeout:       c.RequestTimeout,
		MaxConcurrent: c.MaxConcurrent,
		History:       saved,
		Profile:       profileRoutes,
	}
	if accessConfig.Enabled {
		if !profileConfig.Enabled {
			return config.ErrConfig
		}

		access, err := agentaccess.New(accessConfig, time.Now)
		if err != nil {
			return config.ErrConfig
		}

		draftService, err := drafts.NewService(drafts.NewStore(pool), profileConfig.Ring, confirmedValues{profiles: profileReader}, checkDraftValue)
		if err != nil {
			return config.ErrConfig
		}

		// Set only here: a nil *Access stored in an interface would not be nil
		settings.Tickets = access
		settings.Guard = access.Guard
		draftHandler := drafts.NewHandler(draftService)
		settings.Internal = []httpapi.InternalRoutes{profileHandler, draftHandler}
		settings.Drafts = draftHandler
	} else {
		slog.Info("agent access is off")
	}

	// Mount protected chat routes and start the HTTPS server.
	router, err := httpapi.NewRouter(verifier, agent, slog.Default(), settings)
	if err != nil {
		return err
	}

	server := &http.Server{
		Addr:              ":" + c.Port,
		Handler:           router,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       10 * time.Second,
		WriteTimeout:      c.RequestTimeout + 5*time.Second,
		IdleTimeout:       60 * time.Second,
		MaxHeaderBytes:    32 << 10,
		TLSConfig:         &tls.Config{MinVersion: tls.VersionTLS12, Certificates: []tls.Certificate{certificate}},
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	// The extraction runner stops with the server
	runnerDone := make(chan struct{})
	if runner != nil {
		go func() {
			runner.Run(ctx)
			close(runnerDone)
		}()
	} else {
		close(runnerDone)
	}

	done := make(chan error, 1)
	go func() {
		slog.Info("starting core chat API", "port", c.Port)
		done <- server.ListenAndServeTLS("", "")
	}()
	select {
	case err := <-done:
		if errors.Is(err, http.ErrServerClosed) {
			return nil
		}
		return err
	case <-ctx.Done():
	}

	// Drain active requests before closing the server.
	shutdown, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	if err = server.Shutdown(shutdown); err != nil {
		_ = server.Close()
		return err
	}

	err = <-done

	// Wait for the runner to finish its job, but not for long
	select {
	case <-runnerDone:
	case <-time.After(15 * time.Second):
	}

	if errors.Is(err, http.ErrServerClosed) {
		return nil
	}

	return err
}

func trustedTransport(caFile string) (*http.Transport, error) {
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.TLSClientConfig = &tls.Config{MinVersion: tls.VersionTLS12}
	if caFile != "" {
		file, err := os.Open(caFile)
		if err != nil {
			return nil, config.ErrConfig
		}

		data, err := io.ReadAll(io.LimitReader(file, 65537))
		_ = file.Close()
		if err != nil || len(data) > 65536 {
			return nil, config.ErrConfig
		}

		roots, err := x509.SystemCertPool()
		if err != nil {
			roots = x509.NewCertPool()
		}

		if !roots.AppendCertsFromPEM(data) {
			return nil, config.ErrConfig
		}

		transport.TLSClientConfig.RootCAs = roots
	}

	return transport, nil
}

// profileSource reads the citizen's profile; the agent's route and the draft checks share one, so they always agree.
type profileSource interface {
	Profile(ctx context.Context, owner citizen.Owner) (profile.Profile, int64, error)
}

// detailedProfiles adds the auth-service Profile page values to the document-confirmed profile.
type detailedProfiles struct {
	*profile.Service
	details *authdetails.Client
}

// Profile is the document profile plus the auth values it lacks; without auth-service it is the document profile alone.
func (d detailedProfiles) Profile(ctx context.Context, owner citizen.Owner) (profile.Profile, int64, error) {
	current, revision, err := d.Service.Profile(ctx, owner)
	if err != nil {
		return current, revision, err
	}

	extra, err := d.details.Details(ctx, owner)
	if err != nil {
		slog.Warn("auth profile details unavailable")
		return current, revision, nil
	}

	return authdetails.Merge(current, extra), revision, nil
}

// withAuthDetails wraps the profile service when CORE_AUTH_DETAILS_URL is set; otherwise it is used as it is.
func withAuthDetails(service *profile.Service) (profilehttp.Service, error) {
	settings, err := authdetails.LoadConfig()
	if err != nil {
		return nil, err
	}

	if !settings.Enabled {
		return service, nil
	}

	client, err := authdetails.New(settings)
	if err != nil {
		return nil, err
	}

	return detailedProfiles{Service: service, details: client}, nil
}

// confirmedValues gives drafts the citizen's confirmed profile values by field name.
type confirmedValues struct{ profiles profileSource }

func (c confirmedValues) ConfirmedValues(ctx context.Context, owner citizen.Owner) (map[string]string, error) {
	current, _, err := c.profiles.Profile(ctx, owner)
	if err != nil {
		return nil, err
	}

	values := make(map[string]string, len(current.Fields))
	for name, field := range current.Fields {
		values[name] = field.Value
	}

	return values, nil
}

// checkDraftValue checks typed NIC numbers and birth dates with the profile rules; other fields pass.
func checkDraftValue(name, value string) bool {
	if name != "nic_number" && name != "date_of_birth" {
		return true
	}

	return profile.CheckValue(name, value, time.Now())
}
