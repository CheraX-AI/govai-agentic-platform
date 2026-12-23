package drafts

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

const (
	testForm   = "demo_tin_registration"
	otherForm  = "other_form"
	draftOne   = "123e4567-e89b-42d3-a456-426614174000"
	draftOther = "223e4567-e89b-42d3-a456-426614174000"
)

type fakeSealer struct{ aads [][]byte }

func (f *fakeSealer) Seal(plaintext, aad []byte) ([]byte, error) {
	f.aads = append(f.aads, aad)

	return append([]byte("sealed:"), plaintext...), nil
}

func (f *fakeSealer) Open(sealed, aad []byte) ([]byte, error) {
	if !bytes.HasPrefix(sealed, []byte("sealed:")) || len(f.aads) == 0 || !bytes.Equal(f.aads[len(f.aads)-1], aad) {
		return nil, errors.New("synthetic open failure")
	}

	return sealed[len("sealed:"):], nil
}

type fakeConfirmed struct {
	values map[string]string
	err    error
	loads  int
}

func (f *fakeConfirmed) ConfirmedValues(context.Context, citizen.Owner) (map[string]string, error) {
	f.loads++

	return f.values, f.err
}

type fakeStore struct {
	rows map[string]Sealed
	by   map[string]string // owner subject + form -> id
	own  map[string]string // id -> owner subject

	lists   map[string][]Summary // owner subject -> summaries
	listErr error
}

func newFakeStore() *fakeStore {
	return &fakeStore{rows: map[string]Sealed{}, by: map[string]string{}, own: map[string]string{}}
}

func (f *fakeStore) Get(_ context.Context, owner citizen.Owner, id string) (Sealed, error) {
	if f.own[id] != owner.Subject {
		return Sealed{}, ErrNotFound
	}

	return f.rows[id], nil
}

func (f *fakeStore) List(_ context.Context, owner citizen.Owner) ([]Summary, error) {
	return f.lists[owner.Subject], f.listErr
}

func (f *fakeStore) FindByForm(_ context.Context, owner citizen.Owner, formID string) (string, bool, error) {
	id, ok := f.by[owner.Subject+"/"+formID]

	return id, ok, nil
}

func (f *fakeStore) Put(_ context.Context, owner citizen.Owner, draft Sealed) error {
	f.rows[draft.ID] = draft
	f.by[owner.Subject+"/"+draft.FormID] = draft.ID
	f.own[draft.ID] = owner.Subject

	return nil
}

func (f *fakeStore) SetStatus(_ context.Context, owner citizen.Owner, id, from, to string) (bool, error) {
	row, ok := f.rows[id]
	if !ok || f.own[id] != owner.Subject || row.Status != from {
		return false, nil
	}

	row.Status = to
	f.rows[id] = row

	return true, nil
}

type fixture struct {
	service   *Service
	store     *fakeStore
	sealer    *fakeSealer
	confirmed *fakeConfirmed
}

func newFixture(t *testing.T) *fixture {
	t.Helper()

	store, sealer := newFakeStore(), &fakeSealer{}
	confirmed := &fakeConfirmed{values: map[string]string{"full_name": "Test Citizen", "nic_number": "000000000V"}}
	check := func(name, value string) bool { return name != "nic_number" || value == "000000000V" }
	service, err := NewService(store, sealer, confirmed, check)
	if err != nil {
		t.Fatal(err)
	}

	ids := []string{draftOne, draftOther}
	service.newID = func() (string, error) {
		id := ids[0]
		ids = ids[1:]

		return id, nil
	}

	return &fixture{service: service, store: store, sealer: sealer, confirmed: confirmed}
}

func owner(subject string) citizen.Owner {
	o, _ := citizen.NewOwner("https://issuer.example.test", subject)

	return o
}

func request(values map[string]Value, missing ...string) SaveRequest {
	return SaveRequest{FormID: testForm, FormVersion: "1.0", Values: values, Missing: missing}
}

func TestSaveKeepsConfirmedAndTypedValues(t *testing.T) {
	f := newFixture(t)
	values := map[string]Value{
		"full_name": {Value: "Test Citizen", Source: SourceDocument},
		"email":     {Value: "a.citizen@example.test", Source: SourceCitizenInput},
	}

	result, err := f.service.Save(context.Background(), owner("a"), request(values))
	if err != nil || result.Status != StatusReady || result.DraftID != draftOne || len(result.Errors) != 0 {
		t.Fatalf("result %+v err %v", result, err)
	}

	draft, err := f.service.Get(context.Background(), owner("a"), result.DraftID)
	if err != nil || len(draft.Values) != 2 || draft.FormID != testForm || len(draft.Missing) != 0 {
		t.Fatalf("draft %v err %v", draft.Missing, err)
	}
}

func TestSaveWithMissingFieldsIsIncomplete(t *testing.T) {
	f := newFixture(t)

	result, err := f.service.Save(context.Background(), owner("a"), request(nil, "email"))
	if err != nil || result.Status != StatusIncomplete {
		t.Fatalf("result %+v err %v", result, err)
	}
}

func TestSaveDropsRefusedValuesAndReportsThem(t *testing.T) {
	f := newFixture(t)
	values := map[string]Value{
		"full_name":  {Value: "Someone Else", Source: SourceDocument},
		"nic_number": {Value: "111111111V", Source: SourceCitizenInput},
		"email":      {Value: "bad\nvalue", Source: SourceCitizenInput},
		"phone":      {Value: strings.Repeat("9", 1001), Source: SourceCitizenInput},
	}

	result, err := f.service.Save(context.Background(), owner("a"), request(values, "address_line_1"))
	if err != nil {
		t.Fatal(err)
	}

	want := map[string]string{"full_name": CodeNotConfirmed, "nic_number": CodeInvalidFormat, "email": CodeInvalidValue, "phone": CodeInvalidValue}
	if len(result.Errors) != 4 || result.Status != StatusIncomplete {
		t.Fatalf("result %+v", result)
	}

	for index, problem := range result.Errors {
		if want[problem.Field] != problem.Code {
			t.Fatalf("error %d: %+v", index, problem)
		}
	}

	if result.Errors[0].Field != "email" || result.Errors[3].Field != "phone" {
		t.Fatal("errors must be sorted by field name")
	}

	draft, _ := f.service.Get(context.Background(), owner("a"), result.DraftID)
	if len(draft.Values) != 0 || strings.Join(draft.Missing, ",") != "address_line_1,email,full_name,nic_number,phone" {
		t.Fatalf("stored %v missing %v", draft.Values, draft.Missing)
	}
}

func TestConfirmedValuesAreLoadedOnlyWhenNeeded(t *testing.T) {
	f := newFixture(t)

	_, _ = f.service.Save(context.Background(), owner("a"), request(map[string]Value{"email": {Value: "a@example.test", Source: SourceAccount}}))
	if f.confirmed.loads != 0 {
		t.Fatal("confirmed values were loaded without need")
	}

	_, _ = f.service.Save(context.Background(), owner("a"), request(map[string]Value{"full_name": {Value: "Test Citizen", Source: SourceProfile}}))
	if f.confirmed.loads != 1 {
		t.Fatal("confirmed values must be loaded once")
	}

	f.confirmed.err = errors.New("synthetic")
	if _, err := f.service.Save(context.Background(), owner("a"), request(map[string]Value{"full_name": {Value: "x", Source: SourceProfile}})); !errors.Is(err, ErrUnavailable) {
		t.Fatalf("expected ErrUnavailable, got %v", err)
	}
}

func TestShapeRulesAreEnforced(t *testing.T) {
	f := newFixture(t)
	good := map[string]Value{"email": {Value: "a@example.test", Source: SourceCitizenInput}}
	many := map[string]Value{}
	for i := 0; i < 61; i++ {
		many[fmt.Sprintf("field_%d", i)] = Value{Value: "x", Source: SourceCitizenInput}
	}

	cases := map[string]SaveRequest{
		"bad form id":      {FormID: "bad id", FormVersion: "1.0"},
		"bad version":      {FormID: testForm, FormVersion: "-1"},
		"bad draft id":     {DraftID: "NOT-A-UUID", FormID: testForm, FormVersion: "1.0"},
		"upper field name": request(map[string]Value{"Email": good["email"]}),
		"bad source":       request(map[string]Value{"email": {Value: "x", Source: "guess"}}),
		"too many values":  request(many),
		"duplicate":        request(nil, "email", "email"),
		"bad missing name": request(nil, "Bad-Name"),
	}

	for name, req := range cases {
		if _, err := f.service.Save(context.Background(), owner("a"), req); !errors.Is(err, ErrInvalid) {
			t.Fatalf("%s: expected ErrInvalid, got %v", name, err)
		}
	}
}

func TestSecondSaveForTheSameFormUpdatesTheDraft(t *testing.T) {
	f := newFixture(t)

	first, _ := f.service.Save(context.Background(), owner("a"), request(nil, "email"))
	second, err := f.service.Save(context.Background(), owner("a"), request(nil))
	if err != nil || second.DraftID != first.DraftID || second.Status != StatusReady {
		t.Fatalf("first %v second %+v err %v", first.DraftID, second, err)
	}

	named := request(nil)
	named.DraftID = first.DraftID
	if again, err := f.service.Save(context.Background(), owner("a"), named); err != nil || again.DraftID != first.DraftID {
		t.Fatalf("named save %+v err %v", again, err)
	}
}

func TestDraftIDOfAnotherFormOrOwnerIsNotFound(t *testing.T) {
	f := newFixture(t)
	first, _ := f.service.Save(context.Background(), owner("a"), request(nil, "email"))

	other := request(nil)
	other.FormID = otherForm
	other.DraftID = first.DraftID
	if _, err := f.service.Save(context.Background(), owner("a"), other); !errors.Is(err, ErrNotFound) {
		t.Fatalf("other form: expected ErrNotFound, got %v", err)
	}

	stolen := request(nil)
	stolen.DraftID = first.DraftID
	if _, err := f.service.Save(context.Background(), owner("b"), stolen); !errors.Is(err, ErrNotFound) {
		t.Fatalf("other owner: expected ErrNotFound, got %v", err)
	}

	if _, err := f.service.Get(context.Background(), owner("b"), first.DraftID); !errors.Is(err, ErrNotFound) {
		t.Fatalf("get by other owner: expected ErrNotFound, got %v", err)
	}

	if _, err := f.service.Get(context.Background(), owner("a"), "not-a-uuid"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("bad id: expected ErrNotFound, got %v", err)
	}
}

func TestSealingBindsTheOwnerAndTheDraft(t *testing.T) {
	f := newFixture(t)
	result, _ := f.service.Save(context.Background(), owner("a"), request(nil, "email"))

	aad := string(f.sealer.aads[0])
	for _, part := range []string{"application_drafts", "https://issuer.example.test", "a", result.DraftID} {
		if !strings.Contains(aad, part) {
			t.Fatalf("the AAD lacks %q", part)
		}
	}
}

func TestValueIsHiddenFromFmt(t *testing.T) {
	printed := fmt.Sprintf("%v %+v %s", Value{Value: "secret-value", Source: SourceDocument}, SaveRequest{Values: map[string]Value{"x": {Value: "secret-value"}}}, Value{Value: "secret-value"})
	if strings.Contains(printed, "secret-value") {
		t.Fatal("a value was printed")
	}
}

func TestMarkReviewedMovesOnlyAReadyDraft(t *testing.T) {
	f := newFixture(t)
	ctx := context.Background()
	typed := map[string]Value{"email": {Value: "a.citizen@example.test", Source: SourceCitizenInput}}

	// An incomplete draft cannot be confirmed
	saved, err := f.service.Save(ctx, owner("a"), request(typed, "phone"))
	if err != nil || saved.Status != StatusIncomplete {
		t.Fatalf("saved %+v err %v", saved, err)
	}

	if _, err := f.service.MarkReviewed(ctx, owner("a"), saved.DraftID); !errors.Is(err, ErrNotReady) {
		t.Fatalf("incomplete draft: %v", err)
	}

	// A ready draft becomes reviewed, and confirming again gives the same answer
	if _, err := f.service.Save(ctx, owner("a"), request(typed)); err != nil {
		t.Fatal(err)
	}

	for range 2 {
		status, err := f.service.MarkReviewed(ctx, owner("a"), saved.DraftID)
		if err != nil || status != StatusReviewed {
			t.Fatalf("status %q err %v", status, err)
		}
	}
}

func TestMarkReviewedKeepsOtherCitizensOut(t *testing.T) {
	f := newFixture(t)
	ctx := context.Background()
	typed := map[string]Value{"email": {Value: "a.citizen@example.test", Source: SourceCitizenInput}}

	saved, err := f.service.Save(ctx, owner("a"), request(typed))
	if err != nil {
		t.Fatal(err)
	}

	if _, err := f.service.MarkReviewed(ctx, owner("b"), saved.DraftID); !errors.Is(err, ErrNotFound) {
		t.Fatalf("other citizen: %v", err)
	}

	if _, err := f.service.MarkReviewed(ctx, owner("a"), "not-an-id"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("bad id: %v", err)
	}
}

func TestSaveAfterReviewMakesTheDraftReadyAgain(t *testing.T) {
	f := newFixture(t)
	ctx := context.Background()
	typed := map[string]Value{"email": {Value: "a.citizen@example.test", Source: SourceCitizenInput}}

	saved, _ := f.service.Save(ctx, owner("a"), request(typed))
	if _, err := f.service.MarkReviewed(ctx, owner("a"), saved.DraftID); err != nil {
		t.Fatal(err)
	}

	// An edit after the confirmation needs a new confirmation
	typed["email"] = Value{Value: "b.citizen@example.test", Source: SourceCitizenInput}
	again, err := f.service.Save(ctx, owner("a"), request(typed))
	if err != nil || again.Status != StatusReady {
		t.Fatalf("again %+v err %v", again, err)
	}
}

func TestMarkReviewedReportsAConcurrentChange(t *testing.T) {
	f := newFixture(t)
	ctx := context.Background()
	typed := map[string]Value{"email": {Value: "a.citizen@example.test", Source: SourceCitizenInput}}

	saved, _ := f.service.Save(ctx, owner("a"), request(typed))

	// The row changes between the read and the checked update
	f.service.store = racingStore{f.store}
	if _, err := f.service.MarkReviewed(ctx, owner("a"), saved.DraftID); !errors.Is(err, ErrConflict) {
		t.Fatalf("race: %v", err)
	}
}

func TestListKeepsStoreOrder(t *testing.T) {
	f := newFixture(t)
	f.store.lists = map[string][]Summary{"a": {{ID: draftOther}, {ID: draftOne}}}

	summaries, err := f.service.List(context.Background(), owner("a"))
	if err != nil || len(summaries) != 2 || summaries[0].ID != draftOther || summaries[1].ID != draftOne {
		t.Fatalf("summaries %+v err %v", summaries, err)
	}
}

func TestListWithoutDraftsIsEmptyNotNil(t *testing.T) {
	f := newFixture(t)

	summaries, err := f.service.List(context.Background(), owner("a"))
	if err != nil || summaries == nil || len(summaries) != 0 {
		t.Fatalf("summaries %#v err %v", summaries, err)
	}
}

func TestListReportsAStoreFailure(t *testing.T) {
	f := newFixture(t)
	f.store.listErr = ErrUnavailable

	if _, err := f.service.List(context.Background(), owner("a")); !errors.Is(err, ErrUnavailable) {
		t.Fatalf("expected ErrUnavailable, got %v", err)
	}
}

type racingStore struct{ *fakeStore }

func (racingStore) SetStatus(context.Context, citizen.Owner, string, string, string) (bool, error) {
	return false, nil
}

func TestUnnamedSaveKeepsTypedValuesOfTheReusedDraft(t *testing.T) {
	f := newFixture(t)
	ctx := context.Background()
	first := map[string]Value{
		"email":     {Value: "a.citizen@example.test", Source: SourceCitizenInput},
		"full_name": {Value: "Test Citizen", Source: SourceDocument},
	}
	if _, err := f.service.Save(ctx, owner("a"), request(first)); err != nil {
		t.Fatal(err)
	}

	// A new application of the same form sends no draft ID and does not know the typed email
	result, err := f.service.Save(ctx, owner("a"), request(nil, "email", "full_name"))
	if err != nil || result.DraftID != draftOne || result.Status != StatusIncomplete {
		t.Fatalf("result %+v err %v", result, err)
	}

	draft, err := f.service.Get(ctx, owner("a"), draftOne)
	if err != nil {
		t.Fatal(err)
	}

	if draft.Values["email"].Value != "a.citizen@example.test" || len(draft.Values) != 1 {
		t.Fatalf("only the typed value carries over: %d values", len(draft.Values))
	}

	if len(draft.Missing) != 1 || draft.Missing[0] != "full_name" {
		t.Fatalf("missing %v", draft.Missing)
	}
}

func TestUnnamedSaveReplacesTypedValuesItSends(t *testing.T) {
	f := newFixture(t)
	ctx := context.Background()
	typed := map[string]Value{"email": {Value: "a.citizen@example.test", Source: SourceCitizenInput}}
	_, _ = f.service.Save(ctx, owner("a"), request(typed))

	typed["email"] = Value{Value: "b.citizen@example.test", Source: SourceCitizenInput}
	result, err := f.service.Save(ctx, owner("a"), request(typed))
	if err != nil || result.Status != StatusReady {
		t.Fatalf("result %+v err %v", result, err)
	}

	draft, _ := f.service.Get(ctx, owner("a"), draftOne)
	if draft.Values["email"].Value != "b.citizen@example.test" {
		t.Fatal("the sent value must win")
	}
}

func TestNamedSaveReplacesAllValues(t *testing.T) {
	f := newFixture(t)
	ctx := context.Background()
	typed := map[string]Value{"email": {Value: "a.citizen@example.test", Source: SourceCitizenInput}}
	saved, _ := f.service.Save(ctx, owner("a"), request(typed))

	named := request(nil, "email")
	named.DraftID = saved.DraftID
	if _, err := f.service.Save(ctx, owner("a"), named); err != nil {
		t.Fatal(err)
	}

	draft, _ := f.service.Get(ctx, owner("a"), draftOne)
	if len(draft.Values) != 0 || len(draft.Missing) != 1 {
		t.Fatalf("a named save is the whole draft: %d values, missing %v", len(draft.Values), draft.Missing)
	}
}

func TestUnnamedSaveDropsCarriedValuesThatNoLongerPass(t *testing.T) {
	f := newFixture(t)
	ctx := context.Background()
	typed := map[string]Value{"nic_number": {Value: "000000000V", Source: SourceCitizenInput}}
	_, _ = f.service.Save(ctx, owner("a"), request(typed))

	// The checks became stricter since the value was saved
	f.service.check = func(string, string) bool { return false }
	if _, err := f.service.Save(ctx, owner("a"), request(nil, "nic_number")); err != nil {
		t.Fatal(err)
	}

	draft, _ := f.service.Get(ctx, owner("a"), draftOne)
	if len(draft.Values) != 0 {
		t.Fatal("a value that fails the checks must not carry over")
	}
}
