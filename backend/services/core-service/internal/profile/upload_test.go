package profile

import (
	"bytes"
	"context"
	"errors"
	"image/color"
	"strings"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

type fakeSealer struct{ aads [][]byte }

func (f *fakeSealer) Seal(plaintext, aad []byte) ([]byte, error) {
	f.aads = append(f.aads, aad)
	return append([]byte("sealed:"), plaintext...), nil
}

func (f *fakeSealer) Open(sealed, aad []byte) ([]byte, error) {
	f.aads = append(f.aads, aad)
	rest, found := bytes.CutPrefix(sealed, []byte("sealed:"))
	if !found {
		return nil, errors.New("not sealed")
	}

	return rest, nil
}

type fakeStore struct {
	created []NewExtraction
	err     error
	image   []byte
	calls   int
	listed  []Extraction

	executeErr     error
	executeExpires time.Time
	executed       int
}

func (f *fakeStore) CreateExtraction(_ context.Context, e NewExtraction) error {
	f.calls++
	if f.err != nil {
		return f.err
	}
	f.created = append(f.created, e)

	return nil
}

func (f *fakeStore) GetExtraction(context.Context, citizen.Owner, string) (Extraction, error) {
	f.calls++
	return Extraction{ID: "x", Status: StatusPending}, nil
}

func (f *fakeStore) ListExtractions(context.Context, citizen.Owner, int) ([]Extraction, error) {
	f.calls++
	if f.listed != nil {
		return f.listed, nil
	}

	return []Extraction{{ID: "a", Status: StatusFailed, FailureCode: "ocr_rejected"}}, nil
}

func (f *fakeStore) GetImage(context.Context, citizen.Owner, string, string) ([]byte, error) {
	f.calls++
	return f.image, nil
}

func (f *fakeStore) Discard(context.Context, citizen.Owner, string) error {
	f.calls++
	return nil
}

func (f *fakeStore) Execute(_ context.Context, _ citizen.Owner, _ string, expires time.Time) error {
	f.calls++
	f.executed++
	f.executeExpires = expires

	return f.executeErr
}

func (f *fakeStore) GetProfile(context.Context, citizen.Owner) (SealedProfile, bool, error) {
	return SealedProfile{}, false, nil
}

func (f *fakeStore) Confirm(context.Context, citizen.Owner, string, int64, []byte) (int64, error) {
	return 0, nil
}

var testNow = time.Date(2026, 12, 13, 10, 0, 0, 0, time.UTC)

func testConfig() Config {
	return Config{
		Enabled: true, DocumentTypes: []string{DocumentNIC, DocumentBirthCertificate},
		ConsentVersion: "extraction-consent-v1", MaxImageBytes: 5 << 20, Retention: 24 * time.Hour,
	}
}

func testService(t *testing.T, cfg Config) (*Service, *fakeStore, *fakeSealer) {
	t.Helper()

	store, sealer := &fakeStore{}, &fakeSealer{}
	service, err := NewService(cfg, store, store, sealer, func() time.Time { return testNow })
	if err != nil {
		t.Fatal(err)
	}

	return service, store, sealer
}

func testOwner(t *testing.T) citizen.Owner {
	t.Helper()

	owner, err := citizen.NewOwner("https://issuer.test", "citizen-a")
	if err != nil {
		t.Fatal(err)
	}

	return owner
}

func goodRequest(t *testing.T) UploadRequest {
	t.Helper()

	return UploadRequest{
		DocumentType: DocumentNIC, Consent: "extraction-consent-v1",
		Front: jpegBytes(t, 800, 500), Back: pngBytes(t, solid(800, 500, color.White)),
	}
}

func TestNewServiceRejectsNilDependencies(t *testing.T) {
	if _, err := NewService(testConfig(), nil, &fakeStore{}, &fakeSealer{}, time.Now); err == nil {
		t.Error("nil store accepted")
	}
}

func TestUploadRefusals(t *testing.T) {
	disabled := testConfig()
	disabled.Enabled = false

	cases := []struct {
		name   string
		cfg    Config
		change func(*UploadRequest)
		want   error
	}{
		{"disabled", disabled, func(*UploadRequest) {}, ErrDisabled},
		{"unknown type", testConfig(), func(r *UploadRequest) { r.DocumentType = "passport" }, ErrInvalidDocument},
		{"birth certificate with back", testConfig(), func(r *UploadRequest) { r.DocumentType = DocumentBirthCertificate }, ErrInvalidDocument},
		{"missing consent", testConfig(), func(r *UploadRequest) { r.Consent = "" }, ErrConsentRequired},
		{"wrong consent version", testConfig(), func(r *UploadRequest) { r.Consent = "old" }, ErrConsentRequired},
		{"missing front", testConfig(), func(r *UploadRequest) { r.Front = nil }, ErrInvalidDocument},
		{"bad image", testConfig(), func(r *UploadRequest) { r.Front = []byte("not an image") }, ErrInvalidDocument},
	}

	for _, tc := range cases {
		service, store, _ := testService(t, tc.cfg)
		req := goodRequest(t)
		tc.change(&req)

		if _, err := service.Upload(context.Background(), testOwner(t), req); !errors.Is(err, tc.want) {
			t.Errorf("%s: err = %v, want %v", tc.name, err, tc.want)
		}
		if len(store.created) != 0 {
			t.Errorf("%s: something was stored", tc.name)
		}
	}
}

func TestUploadSealsBothSidesWithDistinctAAD(t *testing.T) {
	service, store, sealer := testService(t, testConfig())

	status, err := service.Upload(context.Background(), testOwner(t), goodRequest(t))
	if err != nil || status.Status != StatusPending || !ValidID(status.ID) {
		t.Fatalf("Upload() = %+v, %v", status, err)
	}

	if len(store.created) != 1 || len(store.created[0].Images) != 2 || len(sealer.aads) != 2 {
		t.Fatalf("stored = %+v, aads = %d", store.created, len(sealer.aads))
	}

	if bytes.Equal(sealer.aads[0], sealer.aads[1]) {
		t.Error("the two sides share an AAD")
	}
	for i, side := range []string{"front", "back"} {
		aad := string(sealer.aads[i])
		if !strings.Contains(aad, status.ID) || !strings.Contains(aad, side) {
			t.Errorf("AAD %d lacks the ID or side", i)
		}
	}

	if !store.created[0].ExpiresAt.Equal(testNow.Add(24 * time.Hour)) {
		t.Errorf("ExpiresAt = %v", store.created[0].ExpiresAt)
	}
}

func TestUploadPassesExtractionOpenThrough(t *testing.T) {
	service, store, _ := testService(t, testConfig())
	store.err = ErrExtractionOpen

	if _, err := service.Upload(context.Background(), testOwner(t), goodRequest(t)); !errors.Is(err, ErrExtractionOpen) {
		t.Errorf("err = %v", err)
	}
}

func TestUploadOpenExtractionSkipsDecode(t *testing.T) {
	service, store, sealer := testService(t, testConfig())
	store.listed = []Extraction{{ID: "a", DocumentType: DocumentNIC, Status: StatusCompleted}}
	req := goodRequest(t)
	req.Front = []byte("would fail PrepareImage")

	if _, err := service.Upload(context.Background(), testOwner(t), req); !errors.Is(err, ErrExtractionOpen) {
		t.Errorf("err = %v, want ErrExtractionOpen", err)
	}
	if len(sealer.aads) != 0 || len(store.created) != 0 {
		t.Error("nothing may be sealed or stored")
	}
}

func TestUploadStoreOnlyStoresAStoredExtraction(t *testing.T) {
	service, store, _ := testService(t, testConfig())
	req := goodRequest(t)
	req.StoreOnly = true

	status, err := service.Upload(context.Background(), testOwner(t), req)
	if err != nil || status.Status != StatusStored {
		t.Fatalf("Upload() = %+v, %v", status, err)
	}
	if len(store.created) != 1 || store.created[0].Status != StatusStored {
		t.Errorf("stored = %+v", store.created)
	}
}

func TestUploadDefaultStaysPending(t *testing.T) {
	service, store, _ := testService(t, testConfig())

	status, err := service.Upload(context.Background(), testOwner(t), goodRequest(t))
	if err != nil || status.Status != StatusPending || store.created[0].Status != StatusPending {
		t.Fatalf("Upload() = %+v, %v, stored = %+v", status, err, store.created)
	}
}

func TestUploadStoredExtractionIsOpen(t *testing.T) {
	service, store, _ := testService(t, testConfig())
	store.listed = []Extraction{{ID: "a", DocumentType: DocumentNIC, Status: StatusStored}}

	if _, err := service.Upload(context.Background(), testOwner(t), goodRequest(t)); !errors.Is(err, ErrExtractionOpen) {
		t.Errorf("err = %v, want ErrExtractionOpen", err)
	}
}

func TestExecute(t *testing.T) {
	id := "0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f"
	ctx, owner := context.Background(), testOwner(t)

	service, store, _ := testService(t, testConfig())
	status, err := service.Execute(ctx, owner, id)
	if err != nil || status.ID != id || status.Status != StatusPending || store.executed != 1 {
		t.Fatalf("Execute() = %+v, %v, calls = %d", status, err, store.executed)
	}

	if !store.executeExpires.Equal(testNow.Add(24 * time.Hour)) {
		t.Errorf("Execute() expiry = %v, want now plus retention", store.executeExpires)
	}

	for _, want := range []error{ErrNotFound, ErrNotReady} {
		store.executeErr = want
		if _, err := service.Execute(ctx, owner, id); !errors.Is(err, want) {
			t.Errorf("err = %v, want %v", err, want)
		}
	}

	service, store, _ = testService(t, testConfig())
	if _, err := service.Execute(ctx, owner, "not-an-id"); !errors.Is(err, ErrNotFound) || store.calls != 0 {
		t.Errorf("bad id: err = %v, store calls = %d", err, store.calls)
	}

	off := testConfig()
	off.Enabled = false
	service, store, _ = testService(t, off)
	if _, err := service.Execute(ctx, owner, id); !errors.Is(err, ErrDisabled) || store.calls != 0 {
		t.Errorf("disabled: err = %v, store calls = %d", err, store.calls)
	}
}

func TestConsentVersion(t *testing.T) {
	service, _, _ := testService(t, testConfig())

	if service.ConsentVersion() != "extraction-consent-v1" {
		t.Errorf("ConsentVersion() = %q", service.ConsentVersion())
	}
}

func TestInvalidIDsNeverReachTheStore(t *testing.T) {
	service, store, _ := testService(t, testConfig())
	ctx, owner := context.Background(), testOwner(t)

	if _, err := service.Status(ctx, owner, "not-an-id"); !errors.Is(err, ErrNotFound) {
		t.Error("Status accepted a bad ID")
	}
	if _, err := service.Image(ctx, owner, "not-an-id", "front"); !errors.Is(err, ErrNotFound) {
		t.Error("Image accepted a bad ID")
	}
	if err := service.Discard(ctx, owner, "NOT-AN-ID"); !errors.Is(err, ErrNotFound) {
		t.Error("Discard accepted a bad ID")
	}

	valid := "0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f"
	if _, err := service.Image(ctx, owner, valid, "side"); !errors.Is(err, ErrNotFound) {
		t.Error("Image accepted a bad side")
	}
	if store.calls != 0 {
		t.Errorf("store was called %d times", store.calls)
	}
}

func TestImageOpensWithTheRightAAD(t *testing.T) {
	service, store, sealer := testService(t, testConfig())
	store.image = []byte("sealed:jpeg-bytes")
	id := "0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f"

	plain, err := service.Image(context.Background(), testOwner(t), id, "back")
	if err != nil || string(plain) != "jpeg-bytes" {
		t.Fatalf("Image() = %q, %v", plain, err)
	}

	if want := imageAAD(testOwner(t), id, "back"); !bytes.Equal(sealer.aads[0], want) {
		t.Error("Open used a different AAD")
	}

	store.image = []byte("tampered")
	if _, err := service.Image(context.Background(), testOwner(t), id, "back"); !errors.Is(err, ErrUnavailable) {
		t.Errorf("err = %v, want ErrUnavailable", err)
	}
}

func TestListMapsStatuses(t *testing.T) {
	service, _, _ := testService(t, testConfig())

	items, err := service.List(context.Background(), testOwner(t))
	if err != nil || len(items) != 1 || items[0].FailureCode != "ocr_rejected" {
		t.Errorf("List() = %+v, %v", items, err)
	}
}
