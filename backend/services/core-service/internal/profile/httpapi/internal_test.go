package httpapi

import (
	"encoding/json"
	"errors"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

// internalRouter mounts the internal routes behind a guard stub that records the scope each route asks for.
func internalRouter(service Service, withOwner bool, scopes *[]string) *gin.Engine {
	gin.SetMode(gin.TestMode)
	router := gin.New()
	New(service, maxImage).MountInternal(router, func(scope string) gin.HandlerFunc {
		*scopes = append(*scopes, scope)

		return func(c *gin.Context) {
			if withOwner {
				owner, _ := citizen.NewOwner("https://issuer.test/realms/GovAI", "citizen-a")
				c.Request = c.Request.WithContext(citizen.WithOwner(c.Request.Context(), owner))
			}

			c.Next()
		}
	})

	return router
}

func internalGet(router *gin.Engine, path string) *httptest.ResponseRecorder {
	return do(router, "GET", path, "", nil)
}

func TestInternalRoutesUseTheirScopes(t *testing.T) {
	var scopes []string
	internalRouter(&fakeService{}, true, &scopes)

	if len(scopes) != 2 || scopes[0] != citizen.ScopeProfileRead || scopes[1] != citizen.ScopeDocumentsRead {
		t.Fatalf("scopes = %v", scopes)
	}
}

func TestInternalProfileHoldsValueAndSourceOnly(t *testing.T) {
	var scopes []string
	response := internalGet(internalRouter(&fakeService{}, true, &scopes), "/internal/v1/profile")

	if response.Code != 200 {
		t.Fatalf("status %d", response.Code)
	}

	var body map[string]map[string]map[string]any
	if json.Unmarshal(response.Body.Bytes(), &body) != nil {
		t.Fatal("not JSON")
	}

	field := body["fields"]["full_name"]
	if field["value"] != "Test Citizen Sample" || field["source"] != "document" || len(field) != 2 {
		t.Fatalf("field = %v", field)
	}

	for _, leaked := range []string{"document_type", "extraction_id", "edited", "confirmed_at", "revision"} {
		if strings.Contains(response.Body.String(), leaked) {
			t.Fatalf("leaked %s", leaked)
		}
	}
}

func TestInternalDocumentsHoldIDTypeAndStatusOnly(t *testing.T) {
	var scopes []string
	response := internalGet(internalRouter(&fakeService{}, true, &scopes), "/internal/v1/documents")

	var body map[string][]map[string]any
	if response.Code != 200 || json.Unmarshal(response.Body.Bytes(), &body) != nil || len(body["documents"]) != 1 {
		t.Fatalf("%d %s", response.Code, response.Body)
	}

	document := body["documents"][0]
	if document["document_id"] != testID || document["document_type"] != "nic" || document["review_status"] != "failed" || len(document) != 3 {
		t.Fatalf("document = %v", document)
	}
}

func TestInternalDocumentsOmitStoredDocuments(t *testing.T) {
	var scopes []string
	service := &fakeService{listed: []profile.Status{
		{ID: testID, DocumentType: "nic", Status: profile.StatusStored},
		{ID: "1b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f", DocumentType: "birth_certificate", Status: profile.StatusCompleted},
	}}
	response := internalGet(internalRouter(service, true, &scopes), "/internal/v1/documents")

	var body map[string][]map[string]any
	if response.Code != 200 || json.Unmarshal(response.Body.Bytes(), &body) != nil || len(body["documents"]) != 1 {
		t.Fatalf("%d %s", response.Code, response.Body)
	}
	if body["documents"][0]["review_status"] != "completed" {
		t.Fatalf("document = %v", body["documents"][0])
	}
}

func TestInternalRoutesWithoutAnOwnerAreRefused(t *testing.T) {
	var scopes []string
	router := internalRouter(&fakeService{}, false, &scopes)

	for _, path := range []string{"/internal/v1/profile", "/internal/v1/documents"} {
		if response := internalGet(router, path); response.Code != 401 {
			t.Fatalf("%s: status %d", path, response.Code)
		}
	}
}

func TestInternalStorageErrorIsUnavailable(t *testing.T) {
	var scopes []string
	router := internalRouter(&fakeService{err: errors.New("synthetic storage failure")}, true, &scopes)

	for _, path := range []string{"/internal/v1/profile", "/internal/v1/documents"} {
		response := internalGet(router, path)
		if response.Code != 503 || strings.Contains(response.Body.String(), "synthetic") || !strings.Contains(response.Body.String(), "storage_unavailable") {
			t.Fatalf("%s: %d %s", path, response.Code, response.Body)
		}
	}
}
