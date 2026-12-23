package profile

import (
	"context"
	"crypto/rand"
	"errors"
	"fmt"
	"regexp"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

// Upload errors never hold document data.
var (
	ErrInvalidDocument = errors.New("invalid document upload")
	ErrConsentRequired = errors.New("consent required")
)

const listLimit = 20

var idPattern = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`)

// UploadRequest is one document upload; Back is optional and only for a NIC.
type UploadRequest struct {
	DocumentType, Consent string
	Front, Back           []byte
	StoreOnly             bool // StoreOnly keeps the document stored until Execute
}

// Status is what a citizen may see about an extraction; it holds no document values.
type Status struct {
	ID, DocumentType, Status, FailureCode string
	Attempts                              int
	CreatedAt, ExpiresAt                  time.Time
}

// Service is the citizen-facing use case: upload, list, status, image and discard.
type Service struct {
	cfg         Config
	extractions ExtractionStore
	profiles    ProfileStore
	sealer      Sealer
	now         Clock
	newID       func() (string, error)
}

// NewService builds the service; every dependency is required.
func NewService(cfg Config, extractions ExtractionStore, profiles ProfileStore, sealer Sealer, now Clock) (*Service, error) {
	if extractions == nil || profiles == nil || sealer == nil || now == nil {
		return nil, errors.New("invalid profile service dependencies")
	}

	return &Service{cfg: cfg, extractions: extractions, profiles: profiles, sealer: sealer, now: now, newID: newID}, nil
}

// Upload checks the request and images, seals the images and stores a stored or pending extraction.
func (s *Service) Upload(ctx context.Context, owner citizen.Owner, req UploadRequest) (Status, error) {
	if !s.cfg.Enabled {
		return Status{}, ErrDisabled
	}

	if !contains(s.cfg.DocumentTypes, req.DocumentType) {
		return Status{}, ErrInvalidDocument
	}

	if req.Consent != s.cfg.ConsentVersion {
		return Status{}, ErrConsentRequired
	}

	// The front is required; only a NIC has a back
	if len(req.Front) == 0 || (len(req.Back) > 0 && req.DocumentType != DocumentNIC) {
		return Status{}, ErrInvalidDocument
	}

	// An open extraction of this type makes the upload pointless: refuse before decoding any image
	open, err := s.extractions.ListExtractions(ctx, owner, listLimit)
	if err != nil {
		return Status{}, err
	}
	for _, item := range open {
		if item.DocumentType == req.DocumentType &&
			(item.Status == StatusStored || item.Status == StatusPending || item.Status == StatusProcessing || item.Status == StatusCompleted) {
			return Status{}, ErrExtractionOpen
		}
	}

	id, err := s.newID()
	if err != nil {
		return Status{}, ErrUnavailable
	}

	// Check, re-encode and seal each image under its own AAD
	var images []SealedImage
	for _, item := range []struct {
		side string
		data []byte
	}{{SideFront, req.Front}, {SideBack, req.Back}} {
		if len(item.data) == 0 {
			continue
		}

		prepared, err := PrepareImage(item.data, s.cfg.MaxImageBytes)
		if err != nil {
			return Status{}, ErrInvalidDocument
		}

		sealed, err := s.sealer.Seal(prepared, imageAAD(owner, id, item.side))
		if err != nil {
			return Status{}, ErrUnavailable
		}

		images = append(images, SealedImage{Side: item.side, Sealed: sealed})
	}

	status := StatusPending
	if req.StoreOnly {
		status = StatusStored
	}

	now := s.now()
	expires := now.Add(s.cfg.Retention)
	err = s.extractions.CreateExtraction(ctx, NewExtraction{
		ID: id, DocumentType: req.DocumentType, ConsentVersion: s.cfg.ConsentVersion,
		Owner: owner, Status: status, ExpiresAt: expires, Images: images,
	})
	if err != nil {
		return Status{}, err
	}

	return Status{ID: id, DocumentType: req.DocumentType, Status: status, CreatedAt: now, ExpiresAt: expires}, nil
}

// List returns the owner's last extractions, newest first.
func (s *Service) List(ctx context.Context, owner citizen.Owner) ([]Status, error) {
	items, err := s.extractions.ListExtractions(ctx, owner, listLimit)
	if err != nil {
		return nil, err
	}

	statuses := make([]Status, 0, len(items))
	for _, item := range items {
		statuses = append(statuses, statusOf(item))
	}

	return statuses, nil
}

// Status returns one extraction of the owner.
func (s *Service) Status(ctx context.Context, owner citizen.Owner, id string) (Status, error) {
	if !ValidID(id) {
		return Status{}, ErrNotFound
	}

	item, err := s.extractions.GetExtraction(ctx, owner, id)
	if err != nil {
		return Status{}, err
	}

	return statusOf(item), nil
}

// Image returns the decrypted JPEG of one side while the extraction still holds its images.
func (s *Service) Image(ctx context.Context, owner citizen.Owner, id, side string) ([]byte, error) {
	if !ValidID(id) || (side != SideFront && side != SideBack) {
		return nil, ErrNotFound
	}

	sealed, err := s.extractions.GetImage(ctx, owner, id, side)
	if err != nil {
		return nil, err
	}

	plain, err := s.sealer.Open(sealed, imageAAD(owner, id, side))
	if err != nil {
		return nil, ErrUnavailable
	}

	return plain, nil
}

// Discard drops an extraction that is not being processed or confirmed.
func (s *Service) Discard(ctx context.Context, owner citizen.Owner, id string) error {
	if !ValidID(id) {
		return ErrNotFound
	}

	return s.extractions.Discard(ctx, owner, id)
}

// Execute moves a stored extraction to pending and gives it a fresh retention period.
func (s *Service) Execute(ctx context.Context, owner citizen.Owner, id string) (Status, error) {
	if !s.cfg.Enabled {
		return Status{}, ErrDisabled
	}

	if !ValidID(id) {
		return Status{}, ErrNotFound
	}

	if err := s.extractions.Execute(ctx, owner, id, s.now().Add(s.cfg.Retention)); err != nil {
		return Status{}, err
	}

	return Status{ID: id, Status: StatusPending}, nil
}

// ConsentVersion is the version the web sends back with each upload.
func (s *Service) ConsentVersion() string { return s.cfg.ConsentVersion }

// ValidID reports whether id is a lowercase UUID v4 in text form.
func ValidID(id string) bool { return idPattern.MatchString(id) }

func statusOf(e Extraction) Status {
	return Status{
		ID: e.ID, DocumentType: e.DocumentType, Status: e.Status, FailureCode: e.FailureCode,
		Attempts: e.Attempts, CreatedAt: e.CreatedAt, ExpiresAt: e.ExpiresAt,
	}
}

func contains(items []string, item string) bool {
	for _, candidate := range items {
		if candidate == item {
			return true
		}
	}

	return false
}

func newID() (string, error) {
	b := make([]byte, 16)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}

	b[6] = b[6]&0x0f | 0x40
	b[8] = b[8]&0x3f | 0x80

	return fmt.Sprintf("%x-%x-%x-%x-%x", b[0:4], b[4:6], b[6:8], b[8:10], b[10:]), nil
}
