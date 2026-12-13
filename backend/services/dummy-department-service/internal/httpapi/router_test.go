package httpapi_test

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"testing"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/dummy-department-service/internal/httpapi"
)

func TestDepartmentEndpoints(t *testing.T) {
	handler := httpapi.New()
	get := func(path string) *httptest.ResponseRecorder {
		t.Helper()
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, httptest.NewRequest(http.MethodGet, path, nil))
		if response.Code != http.StatusOK {
			t.Fatalf("GET %s: got %d: %s", path, response.Code, response.Body)
		}
		return response
	}

	catalogue := readJSON(t, get("/services"))
	if want := []any{map[string]any{
		"service_id": "demo_tin_registration", "form_id": "demo_tin_registration",
		"form_version": "1.0", "title": "Demo TIN Registration",
	}}; !reflect.DeepEqual(catalogue["services"], want) {
		t.Fatalf("unexpected catalogue: %v", catalogue)
	}

	path := "/forms/demo_tin_registration"
	schema := readJSON(t, get(path))
	fields := []any{
		map[string]any{"name": "full_name", "type": "string", "required": true},
		map[string]any{"name": "nic_number", "type": "string", "required": true},
		map[string]any{"name": "date_of_birth", "type": "date", "required": true, "format": "date"},
		map[string]any{"name": "gender", "type": "string", "required": true},
		map[string]any{"name": "nationality", "type": "string", "required": true},
		map[string]any{"name": "preferred_language", "type": "string", "required": true},
		map[string]any{"name": "address_line_1", "type": "string", "required": true},
		map[string]any{"name": "address_line_2", "type": "string", "required": false},
		map[string]any{"name": "district", "type": "string", "required": true},
		map[string]any{"name": "province", "type": "string", "required": true},
		map[string]any{"name": "mobile_number", "type": "string", "required": true},
		map[string]any{"name": "email", "type": "string", "required": true, "format": "email"},
	}
	if schema["form_id"] != "demo_tin_registration" || schema["version"] != "1.0" ||
		!reflect.DeepEqual(schema["fields"], fields) {
		t.Fatalf("unexpected schema: %v", schema)
	}

	requirements := readJSON(t, get(path+"/requirements"))
	documents := []any{map[string]any{"document_type": "nic", "title": "National Identity Card"}}
	if requirements["form_id"] != schema["form_id"] || requirements["version"] != schema["version"] ||
		!reflect.DeepEqual(requirements["required_documents"], documents) ||
		!reflect.DeepEqual(requirements["validation_rules"], fields) {
		t.Fatalf("unexpected requirements: %v", requirements)
	}

	document := get(path + "/document")
	if document.Header().Get("Content-Type") != "application/pdf" ||
		document.Header().Get("Content-Disposition") != `attachment; filename="demo_tin_registration_v1.0.pdf"` ||
		!strings.HasPrefix(document.Body.String(), "%PDF-") {
		t.Fatalf("unexpected document response headers: %v", document.Header())
	}
}

func TestUnknownForm(t *testing.T) {
	handler := httpapi.New()
	for _, path := range []string{"/forms/unknown", "/forms/unknown/requirements", "/forms/unknown/document"} {
		t.Run(path, func(t *testing.T) {
			response := httptest.NewRecorder()
			handler.ServeHTTP(response, httptest.NewRequest(http.MethodGet, path, nil))
			if response.Code != http.StatusNotFound {
				t.Fatalf("got %d, want 404", response.Code)
			}
			if body := readJSON(t, response); body["code"] != "form_not_found" {
				t.Fatalf("unexpected error body: %v", body)
			}
		})
	}
}

func TestDepartmentEndpointsRejectWrites(t *testing.T) {
	handler := httpapi.New()
	for _, path := range []string{"/services", "/forms/demo_tin_registration", "/forms/demo_tin_registration/requirements", "/forms/demo_tin_registration/document"} {
		t.Run(path, func(t *testing.T) {
			response := httptest.NewRecorder()
			handler.ServeHTTP(response, httptest.NewRequest(http.MethodPost, path, nil))
			if response.Code != http.StatusMethodNotAllowed {
				t.Fatalf("got %d, want 405", response.Code)
			}
		})
	}
}

func readJSON(t *testing.T, response *httptest.ResponseRecorder) map[string]any {
	t.Helper()
	if contentType := response.Header().Get("Content-Type"); contentType != "application/json" {
		t.Fatalf("unexpected Content-Type: %s", contentType)
	}
	var body map[string]any
	if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil {
		t.Fatalf("decode response: %v", err)
	}
	return body
}
