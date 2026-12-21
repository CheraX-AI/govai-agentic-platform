package httpapi

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"log/slog"
	"mime"
	"net/http"
	"regexp"
	"strings"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/authn"
	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/chat"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/history"
	"github.com/gin-gonic/gin"
)

// requestIDPattern is the request ID rule every GovAI service shares.
var requestIDPattern = regexp.MustCompile(`^[A-Za-z0-9-]{1,64}$`)

func fail(c *gin.Context, status int, code, message string) {
	c.AbortWithStatusJSON(status, gin.H{"error": message, "code": code})
}

// ProfileRoutes mounts routes behind the given protection middleware.
type ProfileRoutes interface {
	Mount(routes gin.IRoutes, protected ...gin.HandlerFunc)
}

// TicketMinter mints the short-lived ticket that lets the agent's tools read only this citizen's data.
type TicketMinter interface {
	Mint(issuer, subject, requestID string, expires time.Time) (string, error)
}

// InternalRoutes mounts mcp-tool-service routes; each route guards itself with a scope check.
type InternalRoutes interface {
	MountInternal(routes gin.IRoutes, guard func(scope string) gin.HandlerFunc)
}

// Settings are the router's deploy-time limits and optional features. Zero values use the defaults.
type Settings struct {
	Origins       []string      // exact browser origins allowed by CORS; empty = none
	Timeout       time.Duration // whole chat request budget (default 30s, 1s-60s)
	MaxConcurrent int           // chats answered at the same time, all users (default 8, 1-64)
	History       history.Agent // saved chats; nil leaves the history routes unmounted
	Profile       ProfileRoutes // document extraction routes; nil leaves them unmounted
	Drafts        ProfileRoutes // the citizen's read-only draft route; nil leaves it unmounted

	Tickets  TicketMinter                       // mints the citizen ticket sent with each chat; nil sends none
	Guard    func(scope string) gin.HandlerFunc // MCP token + ticket scope check; required when Internal is set
	Internal []InternalRoutes                   // /internal/v1 routes for mcp-tool-service; empty leaves them unmounted
}

// NewRouter protects chat requests and applies shared request limits. It stores
// nothing: agent-service owns conversations and their messages.
func NewRouter(
	verifier *authn.Verifier,
	agent chat.Agent,
	logger *slog.Logger,
	settings Settings,
) (*gin.Engine, error) {
	if verifier == nil || agent == nil {
		return nil, errors.New("invalid chat router dependencies")
	}

	if logger == nil {
		logger = slog.Default()
	}

	if len(settings.Internal) > 0 && settings.Guard == nil {
		return nil, errors.New("invalid internal route settings")
	}

	budget := settings.Timeout
	if budget == 0 {
		budget = 30 * time.Second
	}

	if budget < time.Second || budget > time.Minute {
		return nil, errors.New("invalid chat timeout")
	}

	maxConcurrent := settings.MaxConcurrent
	if maxConcurrent == 0 {
		maxConcurrent = 8
	}

	if maxConcurrent < 1 || maxConcurrent > 64 {
		return nil, errors.New("invalid chat concurrency")
	}

	origins := append([]string(nil), settings.Origins...)
	router := gin.New()
	router.HandleMethodNotAllowed = true
	if router.SetTrustedProxies(nil) != nil {
		return nil, errors.New("invalid proxy configuration")
	}

	router.Use(func(c *gin.Context) {
		c.Header("Cache-Control", "no-store")
		c.Header("Pragma", "no-cache")
		c.Header("X-Content-Type-Options", "nosniff")
		var requestID string
		started := time.Now()
		defer func() {
			if recover() != nil {
				logger.Error("request panic", "request_id", requestID)
				if !c.Writer.Written() {
					fail(c, 500, "internal_error", "Unable to process this request.")
				} else {
					c.Abort()
				}
			}

			logger.Info(
				"http request",
				"request_id",
				requestID,
				"method",
				c.Request.Method,
				"route",
				c.FullPath(),
				"status",
				c.Writer.Status(),
				"duration_ms",
				time.Since(started).Milliseconds(),
			)
		}()
		var id [16]byte
		if _, err := rand.Read(id[:]); err != nil {
			fail(c, 503, "request_unavailable", "Service temporarily unavailable.")
			return
		}

		// Keep auth-service's request ID when it is safe, so one web request can be followed through every service
		requestID = hex.EncodeToString(id[:])
		if inbound := c.GetHeader("X-Request-ID"); requestIDPattern.MatchString(inbound) {
			requestID = inbound
		}
		c.Header("X-Request-ID", requestID)
		ctx, cancel := context.WithTimeout(c.Request.Context(), budget)
		defer cancel()
		c.Request = c.Request.WithContext(chat.WithRequestID(ctx, requestID))
		c.Next()
	})
	router.Use(func(c *gin.Context) {
		c.Header("Vary", "Origin")
		origin := c.GetHeader("Origin")
		if origin == "" {
			c.Next()
			return
		}

		allowed := false
		for _, candidate := range origins {
			if candidate == origin {
				allowed = true
			}
		}

		if !allowed || len(c.Request.Header.Values("Origin")) != 1 {
			fail(c, 403, "origin_not_allowed", "Origin is not allowed.")
			return
		}

		c.Header("Access-Control-Allow-Origin", origin)
		c.Header("Access-Control-Expose-Headers", "X-Request-ID, Retry-After")
		if c.Request.Method == http.MethodOptions && c.Request.URL.Path == "/api/chat/message" {
			c.Writer.Header().Add("Vary", "Access-Control-Request-Method")
			c.Writer.Header().Add("Vary", "Access-Control-Request-Headers")
			if c.GetHeader("Access-Control-Request-Method") != "POST" {
				fail(c, 403, "cors_method_not_allowed", "Method is not allowed.")
				return
			}

			for _, field := range strings.Split(c.GetHeader("Access-Control-Request-Headers"), ",") {
				switch strings.ToLower(strings.TrimSpace(field)) {
				case "", "authorization", "content-type":
				default:
					fail(c, 403, "cors_header_not_allowed", "Header is not allowed.")
					return
				}
			}

			c.Header("Access-Control-Allow-Methods", "POST")
			c.Header("Access-Control-Allow-Headers", "Authorization, Content-Type")
			c.AbortWithStatus(204)
			return
		}

		c.Next()
	})
	health := func(c *gin.Context) { c.JSON(200, gin.H{"status": "ok", "service": "govai-core"}) }
	router.GET("/health", health)
	router.GET("/api/health", health)
	slots := make(chan struct{}, maxConcurrent)
	router.POST("/api/chat/message",
		verifier.Authenticate(),
		authn.RequireVerifiedEmail(),
		authn.RequireRole("citizen"),
		func(c *gin.Context) {
			identity, ok := authn.Current(c)
			if !ok {
				fail(c, 401, "unauthorized", "Authentication required.")
				return
			}

			select {
			case slots <- struct{}{}:
				defer func() { <-slots }()
			default:
				c.Header("Retry-After", "1")
				fail(c, 503, "chat_busy", "Chat is busy. Try again shortly.")
				return
			}

			media, params, err := mime.ParseMediaType(c.GetHeader("Content-Type"))
			if err != nil ||
				media != "application/json" ||
				len(c.Request.Header.Values("Content-Type")) != 1 ||
				c.GetHeader("Content-Encoding") != "" {
				fail(c, 415, "unsupported_media_type", "Use application/json.")
				return
			}

			for key, value := range params {
				if key != "charset" || !strings.EqualFold(value, "utf-8") {
					fail(c, 415, "unsupported_media_type", "Use UTF-8 JSON.")
					return
				}
			}

			controller := http.NewResponseController(c.Writer)
			deadline := time.Now().Add(10 * time.Second)
			if parent, ok := c.Request.Context().Deadline(); ok && parent.Before(deadline) {
				deadline = parent
			}

			if err := controller.SetReadDeadline(deadline); err != nil && !errors.Is(err, http.ErrNotSupported) {
				fail(c, 503, "chat_unavailable", "Chat temporarily unavailable.")
				return
			}

			defer func() { _ = controller.SetReadDeadline(time.Time{}) }()
			question, err := chatcontract.Parse(c.Request.Body)
			if err != nil {
				switch {
				case errors.Is(err, chatcontract.ErrTooLarge):
					fail(c, 413, "request_too_large", "Question exceeds the request limit.")
				case errors.Is(err, chatcontract.ErrInvalidConversationID):
					fail(c, 400, "invalid_conversation_id", "conversation_id must be a lowercase UUID.")
				default:
					fail(c, 400, "invalid_message", "Provide a nonempty message of at most 1000 characters.")
				}

				return
			}

			ctx := c.Request.Context()
			if ctx.Err() != nil {
				fail(c, 504, "chat_timeout", "Chat request timed out.")
				return
			}

			// agent-service owns conversations: it creates the ID or checks that this
			// citizen owns it, using the verified token subject, never a client value.
			ctx = chat.WithCitizen(ctx, identity.Subject)

			// The ticket lives only as long as this chat, so tools cannot reuse it later
			if settings.Tickets != nil {
				if deadline, ok := ctx.Deadline(); ok {
					ticket, mintErr := settings.Tickets.Mint(identity.Issuer, identity.Subject, chat.RequestID(ctx), deadline)
					if mintErr != nil {
						logger.Warn("citizen ticket not minted", "request_id", chat.RequestID(ctx))
					} else {
						ctx = chat.WithTicket(ctx, ticket)
					}
				}
			}

			stream := chatcontract.NewStreamWriter(c.Writer)
			streaming := chatcontract.WantsStream(c.Request)
			var reply chatcontract.Reply
			if upstream, ok := agent.(chat.StreamingAgent); streaming && ok {
				reply, err = upstream.AskStream(ctx, question, stream.Text)
			} else {
				reply, err = agent.Ask(ctx, question)
			}
			if err != nil || ctx.Err() != nil {
				if stream.Started() {
					stream.Fail()
					return
				}
				switch {
				case errors.Is(err, context.DeadlineExceeded) || errors.Is(ctx.Err(), context.DeadlineExceeded):
					fail(c, 504, "chat_timeout", "Chat request timed out.")
				// Unknown and other citizens' IDs both get 404, so IDs cannot be probed
				case errors.Is(err, chat.ErrNotFound):
					fail(c, 404, "conversation_not_found", "Conversation not found.")
				// Not an outage: the app resends the same message_id after Retry-After and gets the saved answer
				case errors.Is(err, chat.ErrBusy):
					c.Header("Retry-After", "2")
					fail(c, 503, "answer_pending", "This message is still being answered. Try again shortly.")
				case errors.Is(err, chat.ErrResponse):
					fail(c, 502, "invalid_agent_response", "Unable to retrieve a valid answer.")
				default:
					fail(c, 503, "chat_unavailable", "Chat temporarily unavailable. Try again later.")
				}

				return
			}

			// An agent that answers in a different conversation than the one asked about is broken
			if requested := question.ConversationID(); requested != "" && reply.ConversationID != requested {
				if stream.Started() {
					stream.Fail()
					return
				}
				fail(c, 502, "invalid_agent_response", "Unable to retrieve a valid answer.")
				return
			}

			if streaming {
				if e := stream.Complete(reply); e != nil {
					if stream.Started() {
						stream.Fail()
					} else {
						fail(c, 502, "invalid_agent_response", "Unable to retrieve a valid answer.")
					}
				}
				return
			}
			encoded, err := chatcontract.Encode(reply)
			if err != nil {
				fail(c, 502, "invalid_agent_response", "Unable to retrieve a valid answer.")
				return
			}

			c.Data(200, "application/json; charset=utf-8", encoded)
		})
	if settings.History != nil {
		saved, err := history.NewHandler(settings.History)
		if err != nil {
			return nil, err
		}

		// The same identity checks as chat; the owner is the token subject
		protected := []gin.HandlerFunc{verifier.Authenticate(), authn.RequireVerifiedEmail(), authn.RequireRole("citizen")}
		router.GET("/api/chat/conversations", append(protected, saved.List)...)
		router.GET("/api/chat/conversations/:id/turns", append(protected, saved.Turns)...)
		router.DELETE("/api/chat/conversations/:id", append(protected, saved.Delete)...)
	}

	if settings.Profile != nil {
		settings.Profile.Mount(router, verifier.Authenticate(), authn.RequireVerifiedEmail(), authn.RequireRole("citizen"))
	}

	if settings.Drafts != nil {
		settings.Drafts.Mount(router, verifier.Authenticate(), authn.RequireVerifiedEmail(), authn.RequireRole("citizen"))
	}

	for _, routes := range settings.Internal {
		routes.MountInternal(router, settings.Guard)
	}

	router.NoRoute(func(c *gin.Context) { fail(c, 404, "route_not_found", "Route not found.") })
	router.NoMethod(func(c *gin.Context) { fail(c, 405, "method_not_allowed", "Method not allowed.") })
	return router, nil
}
