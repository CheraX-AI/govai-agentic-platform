package httpapi

import (
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"
	"time"
	"unicode/utf8"

	"github.com/gin-gonic/gin"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

const (
	maxConfirmBody = 16 << 10
	maxDecisions   = 20
	maxEditRunes   = 300
)

// reviewBody is the status fields plus, once completed, the candidates beside the current profile.
func reviewBody(review profile.Review) gin.H {
	body := statusBody(review.Status)
	body["issues"] = append([]string{}, review.Issues...)
	body["profile_revision"] = review.ProfileRevision

	fields := make([]gin.H, 0, len(review.Fields))
	for _, field := range review.Fields {
		var current any
		if field.Current != nil {
			current = gin.H{"value": field.Current.Value, "source": field.Current.Source}
		}

		fields = append(fields, gin.H{
			"name":             field.Name,
			"saved_to_profile": field.SavedToProfile,
			"candidate":        gin.H{"value": field.Candidate.Value, "confidence": field.Candidate.Confidence, "origin": field.Candidate.Origin},
			"current":          current,
			"conflict":         field.Conflict,
		})
	}
	body["fields"] = fields

	return body
}

type confirmBody struct {
	ProfileRevision *int64 `json:"profile_revision"`
	Decisions       map[string]struct {
		Action string `json:"action"`
		Value  string `json:"value"`
	} `json:"decisions"`
}

// confirm saves the citizen's decisions; the strict JSON body is small and unknown keys are refused.
func (h *Handler) confirm(c *gin.Context) {
	owner, ok := owner(c)
	if !ok {
		return
	}

	media, _, err := mime.ParseMediaType(c.GetHeader("Content-Type"))
	if err != nil || media != "application/json" || c.GetHeader("Content-Encoding") != "" {
		failWith(c, 400, "invalid_request", "Use application/json.")
		return
	}

	c.Request.Body = http.MaxBytesReader(c.Writer, c.Request.Body, maxConfirmBody)
	decoder := json.NewDecoder(c.Request.Body)
	decoder.DisallowUnknownFields()

	var body confirmBody
	if err := decoder.Decode(&body); err != nil {
		var tooBig *http.MaxBytesError
		if errors.As(err, &tooBig) {
			failWith(c, 413, "request_too_large", "The request is too large.")
			return
		}

		failWith(c, 400, "invalid_request", "The request is not valid.")
		return
	}

	// Exactly one JSON value
	if _, err := decoder.Token(); !errors.Is(err, io.EOF) {
		failWith(c, 400, "invalid_request", "The request is not valid.")
		return
	}

	if body.ProfileRevision == nil || *body.ProfileRevision < 0 || len(body.Decisions) > maxDecisions {
		failWith(c, 400, "invalid_request", "The request is not valid.")
		return
	}

	request := profile.ConfirmRequest{ProfileRevision: *body.ProfileRevision, Decisions: map[string]profile.Decision{}}
	for name, decision := range body.Decisions {
		if utf8.RuneCountInString(decision.Value) > maxEditRunes {
			failWith(c, 400, "invalid_request", "The request is not valid.")
			return
		}

		request.Decisions[name] = profile.Decision{Action: decision.Action, Value: decision.Value}
	}

	result, err := h.service.Confirm(c.Request.Context(), owner, c.Param("id"), request)
	if err != nil {
		fail(c, err)
		return
	}

	c.JSON(200, gin.H{"profile_revision": result.ProfileRevision, "saved_fields": result.SavedFields})
}

// profile returns the citizen's confirmed application profile.
func (h *Handler) profile(c *gin.Context) {
	owner, ok := owner(c)
	if !ok {
		return
	}

	current, revision, err := h.service.Profile(c.Request.Context(), owner)
	if err != nil {
		fail(c, err)
		return
	}

	fields := gin.H{}
	for name, field := range current.Fields {
		entry := gin.H{"value": field.Value, "source": field.Source, "confirmed_at": field.ConfirmedAt.UTC().Format(time.RFC3339)}
		if field.DocumentType != "" {
			entry["document_type"] = field.DocumentType
		}

		fields[name] = entry
	}

	c.JSON(200, gin.H{"revision": revision, "fields": fields})
}
