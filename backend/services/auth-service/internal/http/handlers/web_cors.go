package handler

import (
	"strings"

	"github.com/gin-gonic/gin"
)

func (h *WebSessionHandler) isPath(path string) bool {
	if path == "/api/v1/web/notifications" {
		return h.notifications != nil
	}
	if path == "/api/v1/web/profile/photo" {
		return h.profile != nil && h.profile.photo != nil
	}
	if path == "/api/v1/web/profile" {
		return h.profile != nil
	}
	if path == "/api/v1/web/chat" {
		return h.chat != nil
	}
	if path == "/api/v1/web/conversations" {
		return h.conversations != nil
	}
	if path == "/api/v1/web/documents" || path == "/api/v1/web/documents/upload" {
		return h.documents != nil
	}

	switch path {
	case "/api/v1/web/login",
		"/api/v1/web/session",
		"/api/v1/web/csrf",
		"/api/v1/web/refresh",
		"/api/v1/web/activity",
		"/api/v1/web/logout":
		return true
	}

	return false
}

func (h *WebSessionHandler) cors(c *gin.Context) {
	c.Header("Vary", "Origin")
	values := c.Request.Header.Values("Origin")
	if len(values) > 1 || (len(values) == 1 && values[0] != h.origin) {
		webFail(c, 403, "origin_rejected")
		return
	}

	if len(values) == 1 {
		c.Header("Access-Control-Allow-Origin", h.origin)
		c.Header("Access-Control-Allow-Credentials", "true")
	}

	if c.Request.Method != "OPTIONS" {
		c.Next()
		return
	}

	if c.Request.TLS == nil || len(values) != 1 {
		webFail(c, 403, "preflight_rejected")
		return
	}

	method := "POST"
	if c.Request.URL.Path == "/api/v1/web/session" || c.Request.URL.Path == "/api/v1/web/csrf" {
		method = "GET"
	}

	c.Writer.Header().Add("Vary", "Access-Control-Request-Method")
	c.Writer.Header().Add("Vary", "Access-Control-Request-Headers")
	if h.profile != nil && (c.Request.URL.Path == "/api/v1/web/profile" || (h.profile.photo != nil && c.Request.URL.Path == "/api/v1/web/profile/photo")) {
		method = "GET"
		requested := c.GetHeader("Access-Control-Request-Method")
		if requested == "PUT" {
			method = requested
		}
	}
	if c.GetHeader("Access-Control-Request-Method") != method {
		webFail(c, 403, "preflight_rejected")
		return
	}

	for _, value := range strings.Split(c.GetHeader("Access-Control-Request-Headers"), ",") {
		switch strings.ToLower(strings.TrimSpace(value)) {
		case "", "content-type", "x-govai-web", "x-csrf-token":
		case "if-match":
			if h.profile == nil || h.profile.photo == nil || c.Request.URL.Path != "/api/v1/web/profile/photo" {
				webFail(c, 403, "preflight_rejected")
				return
			}
		default:
			webFail(c, 403, "preflight_rejected")
			return
		}
	}

	c.Header("Access-Control-Allow-Methods", method)
	headers := "Content-Type, X-GovAI-Web, X-CSRF-Token"
	if h.profile != nil && h.profile.photo != nil && c.Request.URL.Path == "/api/v1/web/profile/photo" {
		headers += ", If-Match"
	}
	c.Header("Access-Control-Allow-Headers", headers)
	c.AbortWithStatus(204)
}
