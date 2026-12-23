// Package httpapi serves the citizen's document extraction routes.
package httpapi

import (
	"context"
	"errors"
	"time"

	"github.com/gin-gonic/gin"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/authn"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

const uploadSlots = 2

// Service is the use case the handlers call; profile.Service implements it.
type Service interface {
	Upload(ctx context.Context, owner citizen.Owner, req profile.UploadRequest) (profile.Status, error)
	List(ctx context.Context, owner citizen.Owner) ([]profile.Status, error)
	Status(ctx context.Context, owner citizen.Owner, id string) (profile.Status, error)
	Image(ctx context.Context, owner citizen.Owner, id, side string) ([]byte, error)
	Discard(ctx context.Context, owner citizen.Owner, id string) error
	Execute(ctx context.Context, owner citizen.Owner, id string) (profile.Status, error)
	ConsentVersion() string
	Review(ctx context.Context, owner citizen.Owner, id string) (profile.Review, error)
	Confirm(ctx context.Context, owner citizen.Owner, id string, req profile.ConfirmRequest) (profile.ConfirmResult, error)
	Profile(ctx context.Context, owner citizen.Owner) (profile.Profile, int64, error)
}

// Handler holds the routes' dependencies.
type Handler struct {
	service       Service
	maxImageBytes int64
	uploads       chan struct{}
}

// New builds the handler; at most two uploads are read at the same time.
func New(service Service, maxImageBytes int64) *Handler {
	return &Handler{service: service, maxImageBytes: maxImageBytes, uploads: make(chan struct{}, uploadSlots)}
}

// Mount registers the routes behind the protected middleware.
func (h *Handler) Mount(routes gin.IRoutes, protected ...gin.HandlerFunc) {
	routes.POST("/api/v1/documents/extractions", with(protected, h.upload)...)
	routes.GET("/api/v1/documents/extractions", with(protected, h.list)...)
	routes.GET("/api/v1/documents/extractions/:id", with(protected, h.status)...)
	routes.GET("/api/v1/documents/extractions/:id/images/:side", with(protected, h.image)...)
	routes.POST("/api/v1/documents/extractions/:id/discard", with(protected, h.discard)...)
	routes.POST("/api/v1/documents/extractions/:id/execute", with(protected, h.execute)...)
	routes.POST("/api/v1/documents/extractions/:id/confirm", with(protected, h.confirm)...)
	routes.GET("/api/v1/profile/application", with(protected, h.profile)...)
}

func with(protected []gin.HandlerFunc, handler gin.HandlerFunc) []gin.HandlerFunc {
	chain := append([]gin.HandlerFunc(nil), protected...)

	return append(chain, handler)
}

// owner reads the verified citizen; it answers 401 and returns false when there is none.
func owner(c *gin.Context) (citizen.Owner, bool) {
	identity, ok := authn.Current(c)
	if ok {
		if o, err := citizen.NewOwner(identity.Issuer, identity.Subject); err == nil {
			return o, true
		}
	}

	failWith(c, 401, "unauthorized", "Authentication required.")

	return citizen.Owner{}, false
}

func failWith(c *gin.Context, status int, code, message string) {
	c.AbortWithStatusJSON(status, gin.H{"error": message, "code": code})
}

// fail maps a module error to its status and code; the body never holds values.
func fail(c *gin.Context, err error) {
	var invalid *profile.InvalidFieldsError
	switch {
	case errors.As(err, &invalid):
		c.AbortWithStatusJSON(422, gin.H{"error": "Some fields are invalid.", "code": "field_invalid", "fields": invalid.Fields})
	case errors.Is(err, profile.ErrInvalidDecision):
		failWith(c, 400, "invalid_request", "The request is not valid.")
	case errors.Is(err, profile.ErrNothingToSave):
		failWith(c, 422, "nothing_to_save", "Choose at least one field to save.")
	case errors.Is(err, profile.ErrProfileChanged):
		failWith(c, 409, "profile_changed", "The profile changed. Review it again.")
	case errors.Is(err, profile.ErrInvalidDocument), errors.Is(err, profile.ErrInvalidImage):
		failWith(c, 400, "invalid_document", "The document could not be accepted.")
	case errors.Is(err, profile.ErrConsentRequired):
		failWith(c, 400, "consent_required", "Consent is required.")
	case errors.Is(err, profile.ErrNotFound):
		failWith(c, 404, "not_found", "Not found.")
	case errors.Is(err, profile.ErrExtractionOpen):
		failWith(c, 409, "extraction_open", "A document of this type is already being processed.")
	case errors.Is(err, profile.ErrNotReady):
		failWith(c, 409, "extraction_not_ready", "The extraction is not ready for this action.")
	case errors.Is(err, profile.ErrDisabled):
		failWith(c, 503, "extraction_unavailable", "Document extraction is not available.")
	default:
		failWith(c, 503, "storage_unavailable", "Storage is temporarily unavailable.")
	}
}

// statusBody is the JSON of one extraction; it holds no document values.
func statusBody(s profile.Status) gin.H {
	body := gin.H{
		"extraction_id": s.ID,
		"document_type": s.DocumentType,
		"status":        s.Status,
		"attempts":      s.Attempts,
		"created_at":    s.CreatedAt.UTC().Format(time.RFC3339),
		"expires_at":    s.ExpiresAt.UTC().Format(time.RFC3339),
	}
	if s.FailureCode != "" {
		body["failure_code"] = s.FailureCode
	}

	return body
}
