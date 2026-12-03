package handlers

import (
	"context"
	"net/http"
	"time"

	"github.com/gin-gonic/gin"
)

// Routes exposes health and readiness; citizen routes are registered separately.
func Routes(connected func() bool, ready func(context.Context) bool) *gin.Engine {
	router := gin.New()
	router.Use(gin.Recovery())
	router.Use(func(c *gin.Context) {
		c.Header("Cache-Control", "no-store")
		c.Header("X-Content-Type-Options", "nosniff")
		c.Next()
	})
	_ = router.SetTrustedProxies(nil)
	router.GET("/health", func(c *gin.Context) {
		c.JSON(http.StatusOK, gin.H{"status": "ok"})
	})
	router.GET("/api/health", func(c *gin.Context) {
		broker := connected()
		status := http.StatusOK
		if !broker {
			status = http.StatusServiceUnavailable
		}
		c.JSON(status, gin.H{"broker_connected": broker})
	})

	// A broker connection alone is not evidence of a usable notification pipeline.
	router.GET("/api/ready", func(c *gin.Context) {
		ctx, cancel := context.WithTimeout(c.Request.Context(), 2*time.Second)
		defer cancel()
		if ready(ctx) {
			c.JSON(http.StatusOK, gin.H{"status": "ready"})
			return
		}
		c.JSON(
			http.StatusServiceUnavailable,
			gin.H{"status": "not_ready", "reason": "processing_unavailable"},
		)
	})
	return router
}
