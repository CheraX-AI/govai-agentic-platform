package httpapi

import (
	"bytes"
	"context"
	"errors"
	"mime/multipart"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gin-gonic/gin"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/authn"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

const (
	testID     = "0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f"
	maxImage   = 1024
	frontBytes = "FRONT-IMAGE-BYTES-SYNTHETIC"
)

type fakeService struct {
	uploadMu       sync.Mutex
	owner          citizen.Owner
	request        profile.UploadRequest
	err            error
	image          []byte
	review         *profile.Review
	confirm        profile.ConfirmResult
	confirmRequest profile.ConfirmRequest
	started        chan struct{}
	release        chan struct{}
	listed         []profile.Status
}

func (f *fakeService) Upload(_ context.Context, owner citizen.Owner, req profile.UploadRequest) (profile.Status, error) {
	// Busy-slot tests capture two uploads concurrently. Protect only recording;
	// the release channel must remain outside the lock so both calls can enter.

	f.uploadMu.Lock()
	f.owner, f.request = owner, req
	f.uploadMu.Unlock()

	if f.started != nil {
		f.started <- struct{}{}
		<-f.release
	}
	if f.err != nil {
		return profile.Status{}, f.err
	}

	status := profile.StatusPending
	if req.StoreOnly {
		status = profile.StatusStored
	}

	return profile.Status{ID: testID, Status: status}, nil
}

func (f *fakeService) List(_ context.Context, owner citizen.Owner) ([]profile.Status, error) {
	f.owner = owner
	if f.listed != nil {
		return f.listed, f.err
	}

	return []profile.Status{{ID: testID, DocumentType: "nic", Status: "failed", FailureCode: "ocr_rejected", CreatedAt: time.Unix(0, 0)}}, f.err
}

func (f *fakeService) Status(_ context.Context, owner citizen.Owner, id string) (profile.Status, error) {
	f.owner = owner
	if f.err != nil {
		return profile.Status{}, f.err
	}

	return profile.Status{ID: id, DocumentType: "nic", Status: "pending"}, nil
}

func (f *fakeService) Image(_ context.Context, owner citizen.Owner, _, _ string) ([]byte, error) {
	f.owner = owner
	return f.image, f.err
}

func (f *fakeService) Discard(_ context.Context, owner citizen.Owner, _ string) error {
	f.owner = owner
	return f.err
}

func (f *fakeService) Execute(_ context.Context, owner citizen.Owner, id string) (profile.Status, error) {
	f.owner = owner
	if f.err != nil {
		return profile.Status{}, f.err
	}

	return profile.Status{ID: id, Status: profile.StatusPending}, nil
}

func (f *fakeService) ConsentVersion() string { return "extraction-consent-v1" }

func newRouter(service Service) *gin.Engine {
	gin.SetMode(gin.TestMode)
	router := gin.New()
	New(service, maxImage).Mount(router, func(c *gin.Context) {
		c.Set("govai.authn.identity", authn.Identity{Issuer: "https://issuer.test/realms/GovAI", Subject: "citizen-a"})
	})

	return router
}

func do(router *gin.Engine, method, path, contentType string, body []byte) *httptest.ResponseRecorder {
	request := httptest.NewRequest(method, path, bytes.NewReader(body))
	if contentType != "" {
		request.Header.Set("Content-Type", contentType)
	}

	recorder := httptest.NewRecorder()
	router.ServeHTTP(recorder, request)

	return recorder
}

type part struct{ name, value string }

func form(t *testing.T, parts ...part) ([]byte, string) {
	t.Helper()

	var body bytes.Buffer
	writer := multipart.NewWriter(&body)
	for _, p := range parts {
		if err := writer.WriteField(p.name, p.value); err != nil {
			t.Fatal(err)
		}
	}
	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}

	return body.Bytes(), writer.FormDataContentType()
}

func goodParts() []part {
	return []part{{"document_type", "nic"}, {"consent", "extraction-consent-v1"}, {"front", frontBytes}}
}

func TestUploadAccepted(t *testing.T) {
	service := &fakeService{}
	body, contentType := form(t, goodParts()...)

	response := do(newRouter(service), "POST", "/api/v1/documents/extractions", contentType, body)

	if response.Code != 202 || !strings.Contains(response.Body.String(), testID) {
		t.Fatalf("status = %d, body = %s", response.Code, response.Body)
	}
	if service.owner.Subject != "citizen-a" || service.request.DocumentType != "nic" || string(service.request.Front) != frontBytes {
		t.Errorf("service got owner %q and request %+v", service.owner.Subject, service.request.DocumentType)
	}
	if strings.Contains(response.Body.String(), frontBytes) {
		t.Error("response holds image bytes")
	}
}

func TestUploadExecutePart(t *testing.T) {
	cases := []struct {
		name      string
		parts     []part
		storeOnly bool
		status    string
	}{
		{"absent", goodParts(), false, "pending"},
		{"true", append(goodParts(), part{"execute", "true"}), false, "pending"},
		{"false", append(goodParts(), part{"execute", "false"}), true, "stored"},
	}

	for _, tc := range cases {
		service := &fakeService{}
		body, contentType := form(t, tc.parts...)

		response := do(newRouter(service), "POST", "/api/v1/documents/extractions", contentType, body)

		if response.Code != 202 || !strings.Contains(response.Body.String(), `"`+tc.status+`"`) || service.request.StoreOnly != tc.storeOnly {
			t.Errorf("%s: status = %d, body = %s, StoreOnly = %v", tc.name, response.Code, response.Body, service.request.StoreOnly)
		}
	}
}

func TestUploadRefusals(t *testing.T) {
	cases := map[string][]part{
		"bad execute":      append(goodParts(), part{"execute", "maybe"}),
		"repeated execute": append(goodParts(), part{"execute", "true"}, part{"execute", "false"}),
		"unknown part":     append(goodParts(), part{"extra", "x"}),
		"repeated part":    append(goodParts(), part{"consent", "again"}),
		"long text":        {{"document_type", strings.Repeat("n", 65)}, {"front", "x"}},
	}

	for name, parts := range cases {
		body, contentType := form(t, parts...)
		response := do(newRouter(&fakeService{}), "POST", "/api/v1/documents/extractions", contentType, body)

		if response.Code != 400 || !strings.Contains(response.Body.String(), "invalid_document") {
			t.Errorf("%s: status = %d, body = %s", name, response.Code, response.Body)
		}
	}
}

func TestUploadOversizePartIs413(t *testing.T) {
	body, contentType := form(t, part{"document_type", "nic"}, part{"front", strings.Repeat("x", maxImage+1)})

	response := do(newRouter(&fakeService{}), "POST", "/api/v1/documents/extractions", contentType, body)

	if response.Code != 413 || !strings.Contains(response.Body.String(), "image_too_large") {
		t.Errorf("status = %d, body = %s", response.Code, response.Body)
	}
}

func TestUploadMissingFrontIsTheServicesError(t *testing.T) {
	service := &fakeService{err: profile.ErrInvalidDocument}
	body, contentType := form(t, part{"document_type", "nic"})

	response := do(newRouter(service), "POST", "/api/v1/documents/extractions", contentType, body)

	if response.Code != 400 {
		t.Errorf("status = %d", response.Code)
	}
}

func TestUploadOversizeBody(t *testing.T) {
	// A long preamble before the first boundary pushes the body past the cap
	body, contentType := form(t, goodParts()...)
	body = append([]byte(strings.Repeat("x\r\n", 40000)), body...)

	response := do(newRouter(&fakeService{}), "POST", "/api/v1/documents/extractions", contentType, body)

	if response.Code != 413 || !strings.Contains(response.Body.String(), "image_too_large") {
		t.Errorf("status = %d, body = %s", response.Code, response.Body)
	}
}

func TestUploadWrongMediaType(t *testing.T) {
	response := do(newRouter(&fakeService{}), "POST", "/api/v1/documents/extractions", "application/json", []byte("{}"))

	if response.Code != 400 {
		t.Errorf("status = %d", response.Code)
	}
}

func TestServiceErrorsMapToStatusAndCode(t *testing.T) {
	cases := []struct {
		err    error
		status int
		code   string
	}{
		{profile.ErrInvalidDocument, 400, "invalid_document"},
		{profile.ErrInvalidImage, 400, "invalid_document"},
		{profile.ErrConsentRequired, 400, "consent_required"},
		{profile.ErrNotFound, 404, "not_found"},
		{profile.ErrExtractionOpen, 409, "extraction_open"},
		{profile.ErrNotReady, 409, "extraction_not_ready"},
		{profile.ErrDisabled, 503, "extraction_unavailable"},
		{errors.New("raw database error with details"), 503, "storage_unavailable"},
	}

	for _, tc := range cases {
		body, contentType := form(t, goodParts()...)
		response := do(newRouter(&fakeService{err: tc.err}), "POST", "/api/v1/documents/extractions", contentType, body)

		if response.Code != tc.status || !strings.Contains(response.Body.String(), `"`+tc.code+`"`) {
			t.Errorf("%v: status = %d, body = %s", tc.err, response.Code, response.Body)
		}
		if strings.Contains(response.Body.String(), "raw database") {
			t.Error("a raw error reached the response")
		}
	}
}

func TestBusySlots(t *testing.T) {
	service := &fakeService{started: make(chan struct{}, 2), release: make(chan struct{})}
	router := newRouter(service)

	done := make(chan struct{}, 2)
	for i := 0; i < 2; i++ {
		go func() {
			body, contentType := form(t, goodParts()...)
			do(router, "POST", "/api/v1/documents/extractions", contentType, body)
			done <- struct{}{}
		}()
	}
	<-service.started
	<-service.started

	body, contentType := form(t, goodParts()...)
	response := do(router, "POST", "/api/v1/documents/extractions", contentType, body)
	close(service.release)
	<-done
	<-done

	if response.Code != 503 || response.Header().Get("Retry-After") != "2" || !strings.Contains(response.Body.String(), "upload_busy") {
		t.Errorf("status = %d, body = %s", response.Code, response.Body)
	}
}

func TestListAndStatus(t *testing.T) {
	router := newRouter(&fakeService{})

	list := do(router, "GET", "/api/v1/documents/extractions", "", nil)
	if list.Code != 200 || !strings.Contains(list.Body.String(), `"items"`) || !strings.Contains(list.Body.String(), "ocr_rejected") {
		t.Errorf("list: %d %s", list.Code, list.Body)
	}

	status := do(router, "GET", "/api/v1/documents/extractions/"+testID, "", nil)
	if status.Code != 200 || strings.Contains(status.Body.String(), "failure_code") {
		t.Errorf("status: %d %s", status.Code, status.Body)
	}
}

func TestListHoldsConsentVersion(t *testing.T) {
	response := do(newRouter(&fakeService{}), "GET", "/api/v1/documents/extractions", "", nil)

	if response.Code != 200 || !strings.Contains(response.Body.String(), `"consent_version":"extraction-consent-v1"`) {
		t.Errorf("list: %d %s", response.Code, response.Body)
	}
}

func TestExecute(t *testing.T) {
	path := "/api/v1/documents/extractions/" + testID + "/execute"

	response := do(newRouter(&fakeService{}), "POST", path, "", nil)
	if response.Code != 202 || !strings.Contains(response.Body.String(), `"status":"pending"`) || !strings.Contains(response.Body.String(), testID) {
		t.Errorf("execute: %d %s", response.Code, response.Body)
	}

	response = do(newRouter(&fakeService{err: profile.ErrNotReady}), "POST", path, "", nil)
	if response.Code != 409 || !strings.Contains(response.Body.String(), "extraction_not_ready") {
		t.Errorf("not ready: %d %s", response.Code, response.Body)
	}

	response = do(newRouter(&fakeService{err: profile.ErrNotFound}), "POST", path, "", nil)
	if response.Code != 404 {
		t.Errorf("not found: %d", response.Code)
	}
}

func TestImageHeaders(t *testing.T) {
	response := do(newRouter(&fakeService{image: []byte("jpeg")}), "GET", "/api/v1/documents/extractions/"+testID+"/images/front", "", nil)

	if response.Code != 200 || response.Header().Get("Content-Type") != "image/jpeg" ||
		response.Header().Get("Cache-Control") != "no-store" || response.Header().Get("Content-Disposition") != "inline" ||
		response.Header().Get("X-Content-Type-Options") != "nosniff" {
		t.Errorf("status = %d, headers = %v", response.Code, response.Header())
	}
}

func TestAnotherOwnersIDIsNotFound(t *testing.T) {
	router := newRouter(&fakeService{err: profile.ErrNotFound})

	for _, call := range [][2]string{
		{"GET", "/api/v1/documents/extractions/" + testID},
		{"GET", "/api/v1/documents/extractions/" + testID + "/images/front"},
		{"POST", "/api/v1/documents/extractions/" + testID + "/discard"},
	} {
		if response := do(router, call[0], call[1], "", nil); response.Code != 404 {
			t.Errorf("%s %s: status = %d", call[0], call[1], response.Code)
		}
	}
}

func TestDiscard(t *testing.T) {
	response := do(newRouter(&fakeService{}), "POST", "/api/v1/documents/extractions/"+testID+"/discard", "", nil)

	if response.Code != 204 {
		t.Errorf("status = %d", response.Code)
	}
}

func TestMissingIdentityIsUnauthorized(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := gin.New()
	New(&fakeService{}, maxImage).Mount(router)

	if response := do(router, "GET", "/api/v1/documents/extractions", "", nil); response.Code != 401 {
		t.Errorf("status = %d", response.Code)
	}
}
