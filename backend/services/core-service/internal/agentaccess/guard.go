package agentaccess

import (
	"crypto/hmac"
	"errors"

	"github.com/gin-gonic/gin"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

// Guard checks the MCP service token and a ticket with the scope, then puts the ticket's owner in the request context.
func (a *Access) Guard(scope string) gin.HandlerFunc {
	return func(c *gin.Context) {
		// Exactly one Authorization header, compared in constant time
		values := c.Request.Header.Values("Authorization")
		if len(values) != 1 || !hmac.Equal([]byte(values[0]), a.token) {
			c.Header("WWW-Authenticate", "Bearer")
			deny(c, 401, "unauthorized", "Missing or invalid service token.")

			return
		}

		tickets := c.Request.Header.Values(TicketHeader)
		if len(tickets) != 1 {
			deny(c, 401, "ticket_invalid", "Missing or invalid citizen ticket.")

			return
		}

		owner, err := a.Verify(tickets[0], scope)
		if err != nil {
			if errors.Is(err, ErrScope) {
				deny(c, 403, "ticket_scope", "The citizen ticket does not allow this.")
			} else {
				deny(c, 401, "ticket_invalid", "Missing or invalid citizen ticket.")
			}

			return
		}

		c.Request = c.Request.WithContext(citizen.WithOwner(c.Request.Context(), owner))
		c.Next()
	}
}

func deny(c *gin.Context, status int, code, message string) {
	c.AbortWithStatusJSON(status, gin.H{"error": message, "code": code})
}
