package httpapi

import (
	"context"
	"errors"
	"strings"
	"testing"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

func (f *fakeService) Review(ctx context.Context, owner citizen.Owner, id string) (profile.Review, error) {
	if f.review != nil {
		f.owner = owner
		return *f.review, f.err
	}

	status, err := f.Status(ctx, owner, id)

	return profile.Review{Status: status, Fields: []profile.FieldReview{}}, err
}

func (f *fakeService) Confirm(_ context.Context, owner citizen.Owner, _ string, req profile.ConfirmRequest) (profile.ConfirmResult, error) {
	f.owner = owner
	f.confirmRequest = req

	return f.confirm, f.err
}

func (f *fakeService) Profile(_ context.Context, owner citizen.Owner) (profile.Profile, int64, error) {
	f.owner = owner
	return profile.Profile{Version: 1, Fields: map[string]profile.ProfileField{
		"full_name": {Value: "Test Citizen Sample", Source: "document", DocumentType: "nic"},
	}}, 2, f.err
}

const confirmPath = "/api/v1/documents/extractions/" + testID + "/confirm"

func TestReviewCompletedShape(t *testing.T) {
	value, origin := "Test Citizen Sample", "ocr_label"
	service := &fakeService{review: &profile.Review{
		Status: profile.Status{ID: testID, DocumentType: "nic", Status: "completed"},
		Issues: []string{"gender_missing"}, ProfileRevision: 3,
		Fields: []profile.FieldReview{{
			Name: "full_name", SavedToProfile: true, Conflict: true,
			Candidate: profile.CandidateView{Value: &value, Confidence: "high", Origin: &origin},
			Current:   &profile.ProfileField{Value: "Someone Else", Source: "citizen_input"},
		}},
	}}

	response := do(newRouter(service), "GET", "/api/v1/documents/extractions/"+testID, "", nil)

	for _, want := range []string{`"profile_revision":3`, `"issues":["gender_missing"]`, `"saved_to_profile":true`, `"conflict":true`, `"source":"citizen_input"`, `"confidence":"high"`} {
		if response.Code != 200 || !strings.Contains(response.Body.String(), want) {
			t.Errorf("missing %s in %d %s", want, response.Code, response.Body)
		}
	}
}

func TestReviewPendingHasEmptyFields(t *testing.T) {
	response := do(newRouter(&fakeService{}), "GET", "/api/v1/documents/extractions/"+testID, "", nil)

	if !strings.Contains(response.Body.String(), `"fields":[]`) || !strings.Contains(response.Body.String(), `"issues":[]`) {
		t.Errorf("body = %s", response.Body)
	}
}

func TestConfirmHappyPath(t *testing.T) {
	service := &fakeService{confirm: profile.ConfirmResult{ProfileRevision: 2, SavedFields: []string{"full_name"}}}
	body := `{"profile_revision": 1, "decisions": {"full_name": {"action": "edit", "value": "Test Citizen Corrected"}}}`

	response := do(newRouter(service), "POST", confirmPath, "application/json", []byte(body))

	if response.Code != 200 || !strings.Contains(response.Body.String(), `"saved_fields":["full_name"]`) {
		t.Fatalf("status = %d, body = %s", response.Code, response.Body)
	}
	if service.confirmRequest.ProfileRevision != 1 || service.confirmRequest.Decisions["full_name"].Value != "Test Citizen Corrected" || service.owner.Subject != "citizen-a" {
		t.Errorf("service got %+v", service.confirmRequest)
	}
}

func TestConfirmErrorMapping(t *testing.T) {
	cases := []struct {
		err    error
		status int
		code   string
	}{
		{&profile.InvalidFieldsError{Fields: []string{"date_of_birth", "nic_number"}}, 422, "field_invalid"},
		{profile.ErrNothingToSave, 422, "nothing_to_save"},
		{profile.ErrInvalidDecision, 400, "invalid_request"},
		{profile.ErrProfileChanged, 409, "profile_changed"},
		{profile.ErrNotReady, 409, "extraction_not_ready"},
		{profile.ErrNotFound, 404, "not_found"},
	}

	for _, tc := range cases {
		response := do(newRouter(&fakeService{err: tc.err}), "POST", confirmPath, "application/json", []byte(`{"profile_revision":0,"decisions":{}}`))

		if response.Code != tc.status || !strings.Contains(response.Body.String(), `"`+tc.code+`"`) {
			t.Errorf("%v: status = %d, body = %s", tc.err, response.Code, response.Body)
		}
	}

	invalid := do(newRouter(&fakeService{err: &profile.InvalidFieldsError{Fields: []string{"nic_number"}}}), "POST", confirmPath, "application/json", []byte(`{"profile_revision":0,"decisions":{}}`))
	if !strings.Contains(invalid.Body.String(), `"fields":["nic_number"]`) {
		t.Errorf("field names missing: %s", invalid.Body)
	}
}

func TestConfirmBadRequests(t *testing.T) {
	cases := map[string]string{
		"unknown key":      `{"profile_revision":0,"decisions":{},"extra":1}`,
		"unknown decision": `{"profile_revision":0,"decisions":{"a":{"action":"accept","x":1}}}`,
		"missing revision": `{"decisions":{}}`,
		"negative":         `{"profile_revision":-1,"decisions":{}}`,
		"two values":       `{"profile_revision":0,"decisions":{}} {}`,
		"not json":         `nope`,
		"long value":       `{"profile_revision":0,"decisions":{"full_name":{"action":"edit","value":"` + strings.Repeat("a", 301) + `"}}}`,
	}

	for name, body := range cases {
		response := do(newRouter(&fakeService{}), "POST", confirmPath, "application/json", []byte(body))
		if response.Code != 400 || !strings.Contains(response.Body.String(), "invalid_request") {
			t.Errorf("%s: status = %d, body = %s", name, response.Code, response.Body)
		}
	}

	if response := do(newRouter(&fakeService{}), "POST", confirmPath, "text/plain", []byte("{}")); response.Code != 400 {
		t.Errorf("wrong media type: status = %d", response.Code)
	}
}

func TestConfirmTooManyDecisionsAndOversizeBody(t *testing.T) {
	var decisions []string
	for i := 0; i < 21; i++ {
		decisions = append(decisions, `"f`+strings.Repeat("a", i)+`":{"action":"keep"}`)
	}
	body := `{"profile_revision":0,"decisions":{` + strings.Join(decisions, ",") + `}}`
	if response := do(newRouter(&fakeService{}), "POST", confirmPath, "application/json", []byte(body)); response.Code != 400 {
		t.Errorf("21 decisions: status = %d", response.Code)
	}

	big := `{"profile_revision":0,"decisions":{},"pad":"` + strings.Repeat("x", 17<<10) + `"}`
	if response := do(newRouter(&fakeService{}), "POST", confirmPath, "application/json", []byte(big)); response.Code != 413 && response.Code != 400 {
		t.Errorf("17 KiB body: status = %d", response.Code)
	}
}

func TestErrorBodiesNeverHoldSubmittedValues(t *testing.T) {
	// An unknown key holding a value, as a buggy client might send it
	service := &fakeService{err: profile.ErrInvalidDecision}
	body := `{"profile_revision":0,"decisions":{"SUBMITTED-SYNTHETIC-VALUE":{"action":"edit","value":"SUBMITTED-SYNTHETIC-VALUE"}}}`

	response := do(newRouter(service), "POST", confirmPath, "application/json", []byte(body))

	if response.Code != 400 || strings.Contains(response.Body.String(), "SUBMITTED-SYNTHETIC-VALUE") {
		t.Errorf("status = %d, error body holds the value: %s", response.Code, response.Body)
	}
}

func TestProfileRoute(t *testing.T) {
	response := do(newRouter(&fakeService{}), "GET", "/api/v1/profile/application", "", nil)

	if response.Code != 200 || !strings.Contains(response.Body.String(), `"revision":2`) || !strings.Contains(response.Body.String(), `"document_type":"nic"`) {
		t.Errorf("status = %d, body = %s", response.Code, response.Body)
	}

	if failed := do(newRouter(&fakeService{err: errors.New("boom")}), "GET", "/api/v1/profile/application", "", nil); failed.Code != 503 {
		t.Errorf("error status = %d", failed.Code)
	}
}
