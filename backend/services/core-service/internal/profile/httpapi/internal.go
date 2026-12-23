package httpapi

import (
	"github.com/gin-gonic/gin"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

// MountInternal registers the profile and document-status routes mcp-tool-service calls with a citizen ticket.
func (h *Handler) MountInternal(routes gin.IRoutes, guard func(scope string) gin.HandlerFunc) {
	routes.GET("/internal/v1/profile", guard(citizen.ScopeProfileRead), h.internalProfile)
	routes.GET("/internal/v1/documents", guard(citizen.ScopeDocumentsRead), h.internalDocuments)
}

// internalOwner reads the citizen the guard took from the ticket; it answers 401 and returns false when there is none.
func internalOwner(c *gin.Context) (citizen.Owner, bool) {
	owner, ok := citizen.OwnerFrom(c.Request.Context())
	if !ok {
		failWith(c, 401, "unauthorized", "Authentication required.")
	}

	return owner, ok
}

// internalProfile returns each confirmed field's value and source only.
func (h *Handler) internalProfile(c *gin.Context) {
	owner, ok := internalOwner(c)
	if !ok {
		return
	}

	current, _, err := h.service.Profile(c.Request.Context(), owner)
	if err != nil {
		fail(c, err)
		return
	}

	fields := gin.H{}
	for name, field := range current.Fields {
		if field.Value == "" {
			continue
		}

		fields[name] = gin.H{"value": field.Value, "source": field.Source}
	}

	c.JSON(200, gin.H{"fields": fields})
}

// internalDocuments returns each document's ID, type and review status, never its values.
func (h *Handler) internalDocuments(c *gin.Context) {
	owner, ok := internalOwner(c)
	if !ok {
		return
	}

	statuses, err := h.service.List(c.Request.Context(), owner)
	if err != nil {
		fail(c, err)
		return
	}

	documents := make([]gin.H, 0, len(statuses))
	for _, status := range statuses {
		// Stored documents are not offered to the agent until the citizen executes them
		if status.Status == profile.StatusStored {
			continue
		}

		documents = append(documents, gin.H{
			"document_id":   status.ID,
			"document_type": status.DocumentType,
			"review_status": status.Status,
		})
	}

	c.JSON(200, gin.H{"documents": documents})
}
