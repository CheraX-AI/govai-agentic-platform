package drafts

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/authn"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

func handlerRouter(t *testing.T, withOwner bool) *gin.Engine {
	t.Helper()
	gin.SetMode(gin.TestMode)

	f := newFixture(t)
	router := gin.New()
	NewHandler(f.service).MountInternal(router, func(string) gin.HandlerFunc {
		return func(c *gin.Context) {
			if withOwner {
				c.Request = c.Request.WithContext(citizen.WithOwner(context.Background(), owner("a")))
			}

			c.Next()
		}
	})

	return router
}

func send(router *gin.Engine, method, path, contentType, body string) *httptest.ResponseRecorder {
	request := httptest.NewRequest(method, path, strings.NewReader(body))
	if contentType != "" {
		request.Header.Set("Content-Type", contentType)
	}

	recorder := httptest.NewRecorder()
	router.ServeHTTP(recorder, request)

	return recorder
}

const saveJSON = `{"form_id":"demo_tin_registration","form_version":"1.0","field_values":{"email":{"value":"a@example.test","source":"citizen_input"}},"missing_fields":["phone"]}`

func TestSaveAndGetHaveTheExactKeys(t *testing.T) {
	router := handlerRouter(t, true)

	saved := send(router, "PUT", "/internal/v1/drafts", "application/json", saveJSON)
	var savedBody map[string]any
	if saved.Code != 200 || json.Unmarshal(saved.Body.Bytes(), &savedBody) != nil || len(savedBody) != 3 {
		t.Fatalf("%d %s", saved.Code, saved.Body)
	}

	if savedBody["status"] != "incomplete" || savedBody["draft_id"] != draftOne {
		t.Fatalf("saved %v", savedBody)
	}

	if _, ok := savedBody["validation_errors"].([]any); !ok {
		t.Fatal("validation_errors must be an array, never null")
	}

	got := send(router, "GET", "/internal/v1/drafts/"+draftOne, "", "")
	var body map[string]any
	if got.Code != 200 || json.Unmarshal(got.Body.Bytes(), &body) != nil || len(body) != 6 {
		t.Fatalf("%d %s", got.Code, got.Body)
	}

	for _, key := range []string{"draft_id", "form_id", "form_version", "status", "field_values", "missing_fields"} {
		if _, ok := body[key]; !ok {
			t.Fatalf("missing key %s", key)
		}
	}
}

func TestSaveRefusesBadRequests(t *testing.T) {
	router := handlerRouter(t, true)

	cases := []struct {
		name, contentType, body string
		status                  int
	}{
		{"unknown key", "application/json", `{"form_id":"f","form_version":"1","extra":1}`, 400},
		{"two objects", "application/json", saveJSON + saveJSON, 400},
		{"not json", "application/json", `nope`, 400},
		{"too large", "application/json", `{"form_id":"` + strings.Repeat("a", 65<<10) + `"}`, 413},
		{"wrong media", "text/plain", saveJSON, 415},
		{"no media", "", saveJSON, 415},
		{"bad shape", "application/json", `{"form_id":"bad id","form_version":"1"}`, 400},
	}

	for _, test := range cases {
		if response := send(router, "PUT", "/internal/v1/drafts", test.contentType, test.body); response.Code != test.status {
			t.Fatalf("%s: got %d %s", test.name, response.Code, response.Body)
		}
	}
}

func TestMissingDraftIsNotFound(t *testing.T) {
	router := handlerRouter(t, true)

	response := send(router, "GET", "/internal/v1/drafts/"+draftOne, "", "")
	if response.Code != 404 || !bytes.Contains(response.Body.Bytes(), []byte("draft_not_found")) {
		t.Fatalf("%d %s", response.Code, response.Body)
	}
}

func TestRoutesWithoutAnOwnerAreRefused(t *testing.T) {
	router := handlerRouter(t, false)

	if response := send(router, "PUT", "/internal/v1/drafts", "application/json", saveJSON); response.Code != 401 {
		t.Fatalf("save: %d", response.Code)
	}

	if response := send(router, "GET", "/internal/v1/drafts/"+draftOne, "", ""); response.Code != 401 {
		t.Fatalf("get: %d", response.Code)
	}
}

func citizenRouter(t *testing.T, f *fixture, subject string) *gin.Engine {
	t.Helper()
	gin.SetMode(gin.TestMode)

	router := gin.New()
	handler := NewHandler(f.service)
	handler.MountInternal(router, func(string) gin.HandlerFunc {
		return func(c *gin.Context) {
			c.Request = c.Request.WithContext(citizen.WithOwner(context.Background(), owner("a")))
			c.Next()
		}
	})

	// The protected middleware stores the verified citizen as authn.Authenticate does
	handler.Mount(router, func(c *gin.Context) {
		if subject != "" {
			c.Set("govai.authn.identity", authn.Identity{Issuer: "https://issuer.example.test", Subject: subject})
		}
		c.Next()
	})

	return router
}

const readyJSON = `{"form_id":"demo_tin_registration","form_version":"1.0","field_values":{"email":{"value":"a@example.test","source":"citizen_input"}},"missing_fields":[]}`

func TestReviewRouteConfirmsAReadyDraft(t *testing.T) {
	router := citizenRouter(t, newFixture(t), "a")

	if response := send(router, "PUT", "/internal/v1/drafts", "application/json", readyJSON); response.Code != 200 {
		t.Fatalf("save: %d %s", response.Code, response.Body)
	}

	response := send(router, "POST", "/internal/v1/drafts/"+draftOne+"/review", "", "")
	var body map[string]any
	if response.Code != 200 || json.Unmarshal(response.Body.Bytes(), &body) != nil || body["status"] != "reviewed" || len(body) != 2 {
		t.Fatalf("%d %s", response.Code, response.Body)
	}
}

func TestReviewRouteRefusesAnIncompleteDraft(t *testing.T) {
	router := citizenRouter(t, newFixture(t), "a")
	send(router, "PUT", "/internal/v1/drafts", "application/json", saveJSON)

	response := send(router, "POST", "/internal/v1/drafts/"+draftOne+"/review", "", "")
	if response.Code != 409 || !bytes.Contains(response.Body.Bytes(), []byte("draft_not_ready")) {
		t.Fatalf("%d %s", response.Code, response.Body)
	}
}

func TestCitizenRouteReadsOnlyTheirOwnDraft(t *testing.T) {
	f := newFixture(t)
	router := citizenRouter(t, f, "a")
	send(router, "PUT", "/internal/v1/drafts", "application/json", readyJSON)

	response := send(router, "GET", "/api/v1/drafts/"+draftOne, "", "")
	var body map[string]any
	if response.Code != 200 || json.Unmarshal(response.Body.Bytes(), &body) != nil || body["status"] != "ready_for_review" {
		t.Fatalf("%d %s", response.Code, response.Body)
	}

	if response.Header().Get("Cache-Control") != "no-store" {
		t.Fatal("the draft must not be cached")
	}

	// Another citizen, on the same store, gets not found for the same ID
	stranger := citizenRouter(t, f, "b")
	if response := send(stranger, "GET", "/api/v1/drafts/"+draftOne, "", ""); response.Code != 404 {
		t.Fatalf("stranger: %d", response.Code)
	}
}

func TestCitizenRouteNeedsAVerifiedCitizen(t *testing.T) {
	router := citizenRouter(t, newFixture(t), "")

	if response := send(router, "GET", "/api/v1/drafts/"+draftOne, "", ""); response.Code != 401 {
		t.Fatalf("%d", response.Code)
	}
}

func TestCitizenListShowsOnlyTheirOwnDrafts(t *testing.T) {
	f := newFixture(t)
	updated := time.Date(2026, 1, 2, 8, 34, 5, 0, time.FixedZone("", 5*60*60+30*60))
	f.store.lists = map[string][]Summary{
		"a": {{ID: draftOne, FormID: testForm, FormVersion: "1.0", Status: StatusReady, UpdatedAt: updated}},
		"b": {{ID: draftOther}},
	}

	response := send(citizenRouter(t, f, "a"), "GET", "/api/v1/drafts", "", "")
	want := `{"drafts":[{"draft_id":"` + draftOne + `","form_id":"` + testForm + `","form_version":"1.0","status":"ready_for_review","updated_at":"2026-01-02T03:04:05Z"}]}`
	if response.Code != 200 || response.Body.String() != want {
		t.Fatalf("%d %s", response.Code, response.Body)
	}

	if response.Header().Get("Cache-Control") != "no-store" {
		t.Fatal("the list must not be cached")
	}
}

func TestCitizenListWithoutDraftsIsAnEmptyArray(t *testing.T) {
	response := send(citizenRouter(t, newFixture(t), "a"), "GET", "/api/v1/drafts", "", "")
	if response.Code != 200 || response.Body.String() != `{"drafts":[]}` {
		t.Fatalf("%d %s", response.Code, response.Body)
	}
}

func TestCitizenListNeedsAVerifiedCitizen(t *testing.T) {
	response := send(citizenRouter(t, newFixture(t), ""), "GET", "/api/v1/drafts", "", "")
	if response.Code != 401 {
		t.Fatalf("%d", response.Code)
	}
}

func TestCitizenListReportsAStorageFailure(t *testing.T) {
	f := newFixture(t)
	f.store.listErr = ErrUnavailable

	response := send(citizenRouter(t, f, "a"), "GET", "/api/v1/drafts", "", "")
	if response.Code != 503 || !bytes.Contains(response.Body.Bytes(), []byte("storage_unavailable")) {
		t.Fatalf("%d %s", response.Code, response.Body)
	}
}
