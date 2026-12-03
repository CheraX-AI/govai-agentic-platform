package handlers

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/gin-gonic/gin"
)

// TestHealth prevents broker connectivity from implying pipeline readiness.
func TestHealth(t *testing.T) {
	gin.SetMode(gin.TestMode)
	for _, brokerConnected := range []bool{false, true} {
		for _, pipelineReady := range []bool{false, true} {
			router := Routes(
				func() bool { return brokerConnected },
				func(context.Context) bool { return pipelineReady },
			)
			for path, expected := range map[string]int{
				"/health":     http.StatusOK,
				"/api/health": map[bool]int{true: http.StatusOK, false: http.StatusServiceUnavailable}[brokerConnected],
				"/api/ready":  map[bool]int{true: http.StatusOK, false: http.StatusServiceUnavailable}[pipelineReady],
			} {
				response := httptest.NewRecorder()
				router.ServeHTTP(response, httptest.NewRequest(http.MethodGet, path, nil))
				if response.Code != expected {
					t.Fatalf("%s: expected %d, got %d", path, expected, response.Code)
				}
				var body map[string]any
				if json.Unmarshal(response.Body.Bytes(), &body) != nil {
					t.Fatal("health response is not JSON")
				}
				if response.Header().Get("Cache-Control") != "no-store" {
					t.Fatal("health response can be cached")
				}
			}
			response := httptest.NewRecorder()
			router.ServeHTTP(response, httptest.NewRequest("GET", "/api/notifications", nil))
			if response.Code != http.StatusNotFound {
				t.Fatal("citizen notification API must be registered separately")
			}
		}
	}
}
