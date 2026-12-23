package profile

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

const reviewID = "0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f"

// reviewStore serves one extraction and one profile from memory.
type reviewStore struct {
	extraction  Extraction
	getErr      error
	profile     []byte
	revision    int64
	confirmed   [][]byte
	confirmedAt int64
	confirmErr  error
}

func (r *reviewStore) CreateExtraction(context.Context, NewExtraction) error { return nil }
func (r *reviewStore) GetExtraction(context.Context, citizen.Owner, string) (Extraction, error) {
	return r.extraction, r.getErr
}
func (r *reviewStore) ListExtractions(context.Context, citizen.Owner, int) ([]Extraction, error) {
	return nil, nil
}
func (r *reviewStore) GetImage(context.Context, citizen.Owner, string, string) ([]byte, error) {
	return nil, nil
}
func (r *reviewStore) Discard(context.Context, citizen.Owner, string) error            { return nil }
func (r *reviewStore) Execute(context.Context, citizen.Owner, string, time.Time) error { return nil }
func (r *reviewStore) GetProfile(context.Context, citizen.Owner) (SealedProfile, bool, error) {
	if r.profile == nil {
		return SealedProfile{}, false, nil
	}

	return SealedProfile{Sealed: r.profile, Revision: r.revision}, true, nil
}

func (r *reviewStore) Confirm(_ context.Context, _ citizen.Owner, _ string, expected int64, sealed []byte) (int64, error) {
	r.confirmed = append(r.confirmed, sealed)
	r.confirmedAt = expected

	return expected + 1, r.confirmErr
}

type reviewSetup struct {
	service *Service
	store   *reviewStore
	sealer  *fakeSealer
	owner   citizen.Owner
}

func newReviewSetup(t *testing.T) *reviewSetup {
	t.Helper()

	owner := testOwner(t)
	result := resultMap(DocumentNIC)
	fields := result["fields"].(map[string]any)
	fields["date_of_birth"] = map[string]any{"value": "1990-05-16", "confidence": "high", "origin": "ocr_label", "side": "front"}
	fields["date_of_issue"] = map[string]any{"value": "2020-02-01", "confidence": "high", "origin": "ocr_label", "side": "back"}

	store := &reviewStore{extraction: Extraction{
		ID: reviewID, DocumentType: DocumentNIC, Status: StatusCompleted, Owner: owner,
		SealedResult: append([]byte("sealed:"), encodeJSON(result)...),
	}}
	sealer := &fakeSealer{}
	service, err := NewService(testConfig(), store, store, sealer, func() time.Time { return testNow })
	if err != nil {
		t.Fatal(err)
	}

	return &reviewSetup{service, store, sealer, owner}
}

func (s *reviewSetup) storeProfile(t *testing.T, revision int64, fields map[string]ProfileField) {
	t.Helper()

	s.store.profile = append([]byte("sealed:"), encodeJSON(Profile{Version: 1, Fields: fields})...)
	s.store.revision = revision
}

func (s *reviewSetup) confirm(req ConfirmRequest) (ConfirmResult, error) {
	return s.service.Confirm(context.Background(), s.owner, reviewID, req)
}

func accept(names ...string) map[string]Decision {
	decisions := map[string]Decision{}
	for _, name := range names {
		decisions[name] = Decision{Action: "accept"}
	}

	return decisions
}

func (s *reviewSetup) savedProfile(t *testing.T) Profile {
	t.Helper()

	if len(s.store.confirmed) != 1 {
		t.Fatalf("confirmed %d times", len(s.store.confirmed))
	}

	var saved Profile
	if err := json.Unmarshal(bytes.TrimPrefix(s.store.confirmed[0], []byte("sealed:")), &saved); err != nil || saved.Version != 1 {
		t.Fatalf("saved profile = %+v, %v", saved, err)
	}

	return saved
}

func TestConfirmAcceptsSavableFields(t *testing.T) {
	setup := newReviewSetup(t)

	result, err := setup.confirm(ConfirmRequest{Decisions: accept("nic_number", "full_name", "date_of_birth")})
	if err != nil || result.ProfileRevision != 1 || !reflect.DeepEqual(result.SavedFields, []string{"nic_number", "full_name", "date_of_birth"}) {
		t.Fatalf("Confirm() = %+v, %v", result, err)
	}

	saved := setup.savedProfile(t)
	if saved.Fields["full_name"].Value != "Test Citizen Sample" || saved.Fields["full_name"].Source != SourceDocument ||
		saved.Fields["full_name"].Edited || saved.Fields["full_name"].ExtractionID != reviewID {
		t.Errorf("full_name = %+v", saved.Fields["full_name"])
	}
	if _, found := saved.Fields["date_of_issue"]; found {
		t.Error("a document-only field was saved")
	}

	if !bytes.Equal(setup.sealer.aads[len(setup.sealer.aads)-1], profileAAD(setup.owner)) {
		t.Error("the profile was sealed with a different AAD")
	}
}

func TestConfirmEdit(t *testing.T) {
	setup := newReviewSetup(t)

	_, err := setup.confirm(ConfirmRequest{Decisions: map[string]Decision{
		"full_name":     {Action: "edit", Value: "  Test Citizen Corrected "},
		"date_of_birth": {Action: "edit", Value: "1990-05-16"},
	}})
	if err != nil {
		t.Fatal(err)
	}

	saved := setup.savedProfile(t)
	if saved.Fields["full_name"].Value != "Test Citizen Corrected" || !saved.Fields["full_name"].Edited {
		t.Errorf("edited name = %+v", saved.Fields["full_name"])
	}
	if saved.Fields["date_of_birth"].Edited {
		t.Error("an edit to the same value must not count as edited")
	}
}

func TestConfirmKeepLeavesCurrentValue(t *testing.T) {
	setup := newReviewSetup(t)
	setup.storeProfile(t, 4, map[string]ProfileField{"full_name": {Value: "Existing Person", Source: SourceCitizenInput}})

	_, err := setup.confirm(ConfirmRequest{ProfileRevision: 4, Decisions: map[string]Decision{
		"full_name": {Action: "keep"}, "nic_number": {Action: "accept"},
	}})
	if err != nil {
		t.Fatal(err)
	}

	saved := setup.savedProfile(t)
	if saved.Fields["full_name"].Value != "Existing Person" || saved.Fields["nic_number"].Value != "199013700000" {
		t.Errorf("saved = %+v", saved.Fields)
	}
	if setup.store.confirmedAt != 4 {
		t.Errorf("expected revision = %d", setup.store.confirmedAt)
	}
}

func TestConfirmInvalidDecisions(t *testing.T) {
	cases := map[string]struct {
		decisions map[string]Decision
		fields    []string
	}{
		"accept on a null candidate": {accept("gender"), []string{"gender"}},
		"document-only field":        {accept("date_of_issue"), []string{"date_of_issue"}},
		"unknown action":             {map[string]Decision{"full_name": {Action: "delete"}}, []string{"full_name"}},
		"value on accept":            {map[string]Decision{"full_name": {Action: "accept", Value: "x y"}}, []string{"full_name"}},
		"empty edit":                 {map[string]Decision{"full_name": {Action: "edit", Value: "  "}}, []string{"full_name"}},
		"bad edited value":           {map[string]Decision{"full_name": {Action: "edit", Value: "Test 123"}}, []string{"full_name"}},
	}

	for name, tc := range cases {
		setup := newReviewSetup(t)
		_, err := setup.confirm(ConfirmRequest{Decisions: tc.decisions})

		var invalid *InvalidFieldsError
		if !errors.As(err, &invalid) || !reflect.DeepEqual(invalid.Fields, tc.fields) {
			t.Errorf("%s: err = %v", name, err)
		}
		if len(setup.store.confirmed) != 0 {
			t.Errorf("%s: something was saved", name)
		}
	}
}

func TestConfirmUnknownDecisionKeyIsNotEchoed(t *testing.T) {
	setup := newReviewSetup(t)

	_, err := setup.confirm(ConfirmRequest{Decisions: accept("UNKNOWN-KEY-SYNTHETIC-VALUE")})

	var invalid *InvalidFieldsError
	if !errors.Is(err, ErrInvalidDecision) || errors.As(err, &invalid) || strings.Contains(err.Error(), "SYNTHETIC") {
		t.Errorf("err = %v", err)
	}
}

func TestConfirmStaleRevisionSealsNothing(t *testing.T) {
	setup := newReviewSetup(t)
	setup.storeProfile(t, 2, map[string]ProfileField{})
	sealsBefore := len(setup.sealer.aads)

	if _, err := setup.confirm(ConfirmRequest{ProfileRevision: 1, Decisions: accept("full_name")}); !errors.Is(err, ErrProfileChanged) {
		t.Errorf("err = %v", err)
	}
	if len(setup.sealer.aads) != sealsBefore+2 {
		t.Errorf("sealer calls grew by %d: nothing may be sealed", len(setup.sealer.aads)-sealsBefore)
	}
}

func TestConfirmNicDobMismatchAfterEdit(t *testing.T) {
	setup := newReviewSetup(t)

	_, err := setup.confirm(ConfirmRequest{Decisions: map[string]Decision{
		"nic_number": {Action: "accept"}, "date_of_birth": {Action: "edit", Value: "1991-05-16"},
	}})

	var invalid *InvalidFieldsError
	if !errors.As(err, &invalid) || !reflect.DeepEqual(invalid.Fields, []string{"date_of_birth", "nic_number"}) {
		t.Errorf("err = %v", err)
	}
}

func TestConfirmNothingToSave(t *testing.T) {
	setup := newReviewSetup(t)

	if _, err := setup.confirm(ConfirmRequest{Decisions: map[string]Decision{"full_name": {Action: "keep"}}}); !errors.Is(err, ErrNothingToSave) {
		t.Errorf("err = %v", err)
	}
}

func TestConfirmNotCompletedAndOtherOwner(t *testing.T) {
	setup := newReviewSetup(t)
	setup.store.extraction.Status = StatusPending
	if _, err := setup.confirm(ConfirmRequest{Decisions: accept("full_name")}); !errors.Is(err, ErrNotReady) {
		t.Errorf("pending: err = %v", err)
	}

	setup = newReviewSetup(t)
	setup.store.getErr = ErrNotFound
	if _, err := setup.confirm(ConfirmRequest{Decisions: accept("full_name")}); !errors.Is(err, ErrNotFound) {
		t.Errorf("other owner: err = %v", err)
	}
}

func TestReviewCompleted(t *testing.T) {
	setup := newReviewSetup(t)
	setup.storeProfile(t, 3, map[string]ProfileField{"full_name": {Value: "Someone Else", Source: SourceCitizenInput}})

	review, err := setup.service.Review(context.Background(), setup.owner, reviewID)
	if err != nil || review.ProfileRevision != 3 || len(review.Fields) != len(CandidateNames(DocumentNIC)) {
		t.Fatalf("Review() = %+v, %v", review, err)
	}

	name := review.Fields[1]
	if name.Name != "full_name" || !name.Conflict || name.Current == nil || name.Current.Value != "Someone Else" {
		t.Errorf("full_name review = %+v", name)
	}
	if review.Fields[0].Name != "nic_number" || review.Fields[0].Conflict || review.Fields[0].Current != nil {
		t.Errorf("nic_number review = %+v", review.Fields[0])
	}
	if last := review.Fields[len(review.Fields)-1]; last.Name != "date_of_issue" || last.SavedToProfile {
		t.Errorf("date_of_issue review = %+v", last)
	}
}

func TestReviewPendingHasNoFields(t *testing.T) {
	setup := newReviewSetup(t)
	setup.store.extraction.Status = StatusPending
	setup.store.extraction.SealedResult = nil

	review, err := setup.service.Review(context.Background(), setup.owner, reviewID)
	if err != nil || len(review.Fields) != 0 || review.Status.Status != StatusPending {
		t.Errorf("Review() = %+v, %v", review, err)
	}
}

func TestProfileEmpty(t *testing.T) {
	setup := newReviewSetup(t)

	current, revision, err := setup.service.Profile(context.Background(), setup.owner)
	if err != nil || revision != 0 || current.Version != 1 || len(current.Fields) != 0 {
		t.Errorf("Profile() = %+v, %d, %v", current, revision, err)
	}
}
