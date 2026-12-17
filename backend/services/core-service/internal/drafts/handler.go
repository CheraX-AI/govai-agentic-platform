package drafts

import (
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"

	"github.com/gin-gonic/gin"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

const maxBodyBytes = 64 << 10

// Handler serves the internal draft routes.
type Handler struct{ service *Service }

// NewHandler returns the handler for a service.
func NewHandler(service *Service) *Handler { return &Handler{service: service} }

// saveBody is the JSON the agent sends; unknown keys are refused.
type saveBody struct {
	DraftID       string           `json:"draft_id"`
	FormID        string           `json:"form_id"`
	FormVersion   string           `json:"form_version"`
	FieldValues   map[string]Value `json:"field_values"`
	MissingFields []string         `json:"missing_fields"`
}

// MountInternal registers the draft routes mcp-tool-service calls with a citizen ticket.
func (h *Handler) MountInternal(routes gin.IRoutes, guard func(scope string) gin.HandlerFunc) {
	routes.PUT("/internal/v1/drafts", guard(citizen.ScopeDraftsWrite), h.save)
	routes.GET("/internal/v1/drafts/:id", guard(citizen.ScopeDraftsRead), h.get)
}

func (h *Handler) save(c *gin.Context) {
	owner, ok := citizen.OwnerFrom(c.Request.Context())
	if !ok {
		failWith(c, 401, "unauthorized", "Authentication required.")
		return
	}

	media, _, err := mime.ParseMediaType(c.GetHeader("Content-Type"))
	if err != nil || media != "application/json" {
		failWith(c, 415, "unsupported_media_type", "Use application/json.")
		return
	}

	var body saveBody
	decoder := json.NewDecoder(http.MaxBytesReader(c.Writer, c.Request.Body, maxBodyBytes))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&body); err != nil {
		var tooLarge *http.MaxBytesError
		if errors.As(err, &tooLarge) {
			failWith(c, 413, "request_too_large", "The request is too large.")
			return
		}

		failWith(c, 400, "invalid_request", "The request is not valid.")

		return
	}

	// Exactly one JSON object
	if _, err := decoder.Token(); !errors.Is(err, io.EOF) {
		failWith(c, 400, "invalid_request", "The request is not valid.")
		return
	}

	result, err := h.service.Save(c.Request.Context(), owner, SaveRequest{
		DraftID:     body.DraftID,
		FormID:      body.FormID,
		FormVersion: body.FormVersion,
		Values:      body.FieldValues,
		Missing:     body.MissingFields,
	})
	if err != nil {
		fail(c, err)
		return
	}

	problems := make([]gin.H, 0, len(result.Errors))
	for _, problem := range result.Errors {
		problems = append(problems, gin.H{"field": problem.Field, "code": problem.Code})
	}

	c.JSON(200, gin.H{"draft_id": result.DraftID, "status": result.Status, "validation_errors": problems})
}

func (h *Handler) get(c *gin.Context) {
	owner, ok := citizen.OwnerFrom(c.Request.Context())
	if !ok {
		failWith(c, 401, "unauthorized", "Authentication required.")
		return
	}

	draft, err := h.service.Get(c.Request.Context(), owner, c.Param("id"))
	if err != nil {
		fail(c, err)
		return
	}

	c.JSON(200, gin.H{
		"draft_id":       draft.ID,
		"form_id":        draft.FormID,
		"form_version":   draft.FormVersion,
		"status":         draft.Status,
		"field_values":   draft.Values,
		"missing_fields": draft.Missing,
	})
}

func failWith(c *gin.Context, status int, code, message string) {
	c.AbortWithStatusJSON(status, gin.H{"error": message, "code": code})
}

// fail maps a module error to its status and code; the body never holds values.
func fail(c *gin.Context, err error) {
	switch {
	case errors.Is(err, ErrInvalid):
		failWith(c, 400, "invalid_request", "The request is not valid.")
	case errors.Is(err, ErrNotFound):
		failWith(c, 404, "draft_not_found", "The draft was not found.")
	case errors.Is(err, ErrConflict):
		failWith(c, 409, "draft_conflict", "The draft changed at the same time. Try again.")
	default:
		failWith(c, 503, "storage_unavailable", "Storage is temporarily unavailable.")
	}
}
