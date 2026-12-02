package handlers

import (
	"context"
	"net/http"
	"time"

	"github.com/gin-gonic/gin"
)

// Routes exposes foundation health; citizen routes require explicit registration.

type Runtime struct {
	Enabled bool
	Ready   func(context.Context) bool
}

func Routes(connected func() bool, active ...Runtime) *gin.Engine {
	runtime := Runtime{}
	if len(active) == 1 {
		runtime = active[0]
	}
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
		stage := "foundation"
		if runtime.Enabled {
			stage = "processing"
		}
		c.JSON(status, gin.H{
			"stage":              stage,
			"broker_connected":   broker,
			"processing_enabled": runtime.Enabled,
		})
	})

	// A broker connection alone is not evidence of a usable notification pipeline.

	router.GET("/api/ready", func(c *gin.Context) {
		if runtime.Enabled && runtime.Ready != nil {
			ctx, cancel := context.WithTimeout(c.Request.Context(), 2*time.Second)
			defer cancel()
			if runtime.Ready(ctx) {
				c.JSON(http.StatusOK, gin.H{"status": "ready"})
				return
			}
			c.JSON(
				http.StatusServiceUnavailable,
				gin.H{"status": "not_ready", "reason": "processing_unavailable"},
			)
			return
		}
		c.JSON(http.StatusServiceUnavailable, gin.H{
			"status": "not_ready",
			"reason": "persistence_not_implemented",
		})
	})
	return router
}
