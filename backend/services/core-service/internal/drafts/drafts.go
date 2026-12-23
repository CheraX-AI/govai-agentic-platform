// Package drafts stores the review-only application drafts the Application Agent saves; nothing is submitted.
package drafts

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"regexp"
	"sort"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/fieldcrypt"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

// Draft statuses; only the citizen's confirmation moves a ready draft to reviewed, and a later save makes it ready again.
const (
	StatusIncomplete = "incomplete"
	StatusReady      = "ready_for_review"
	StatusReviewed   = "reviewed"
)

// Where a draft value came from.
const (
	SourceDocument     = "document"
	SourceProfile      = "profile"
	SourceAccount      = "account"
	SourceCitizenInput = "citizen_input"
)

// Codes that tell the agent why a value was not kept.
const (
	CodeInvalidValue  = "invalid_value"
	CodeNotConfirmed  = "not_confirmed"
	CodeInvalidFormat = "invalid_format"
)

const (
	maxValues     = 60
	maxMissing    = 60
	maxValueRunes = 1000
	aadVersion    = "govai-core-v1"
	redacted      = "[REDACTED]"
)

var (
	formIDPattern      = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$`)
	formVersionPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$`)
	fieldNamePattern   = regexp.MustCompile(`^[a-z][a-z0-9_]{0,63}$`)
	draftIDPattern     = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`)
)

// Errors never hold values.
var (
	ErrInvalid     = errors.New("invalid application draft")
	ErrNotFound    = errors.New("application draft not found")
	ErrConflict    = errors.New("application draft changed at the same time")
	ErrUnavailable = errors.New("application draft storage unavailable")
	ErrNotReady    = errors.New("application draft is not ready for review")
)

// Value is one draft value and where it came from; it is hidden from fmt and logs.
type Value struct {
	Value  string `json:"value"`
	Source string `json:"source"`
}

// Format hides the value when it is printed with fmt.
func (Value) Format(output fmt.State, _ rune) { _, _ = io.WriteString(output, redacted) }

// LogValue hides the value when it is written to a slog log.
func (Value) LogValue() slog.Value { return slog.StringValue(redacted) }

// SaveRequest is what the agent asks to save; DraftID is empty for the citizen's first draft of a form.
type SaveRequest struct {
	DraftID, FormID, FormVersion string
	Values                       map[string]Value
	Missing                      []string
}

// FieldError names a value that was not kept and why.
type FieldError struct{ Field, Code string }

// SaveResult is what the agent gets back after a save.
type SaveResult struct {
	DraftID, Status string
	Errors          []FieldError
}

// Draft is a saved draft with its values opened.
type Draft struct {
	ID, FormID, FormVersion, Status string
	Values                          map[string]Value
	Missing                         []string
}

// Summary describes a draft in a list; it never holds field values.
type Summary struct {
	ID, FormID, FormVersion, Status string
	UpdatedAt                       time.Time
}

// Sealed is a stored draft; Values holds the encrypted values and missing names.
type Sealed struct {
	ID, FormID, FormVersion, Status string
	Values                          []byte
}

// Sealer encrypts and decrypts with additional authenticated data; fieldcrypt.Ring implements it.
type Sealer interface {
	Seal(plaintext, aad []byte) ([]byte, error)
	Open(sealed, aad []byte) ([]byte, error)
}

// Confirmed gives the citizen's confirmed profile values by field name.
type Confirmed interface {
	ConfirmedValues(ctx context.Context, owner citizen.Owner) (map[string]string, error)
}

// Store keeps sealed drafts; every call is limited to the owner.
type Store interface {
	Get(ctx context.Context, owner citizen.Owner, id string) (Sealed, error)
	FindByForm(ctx context.Context, owner citizen.Owner, formID string) (string, bool, error)
	Put(ctx context.Context, owner citizen.Owner, draft Sealed) error
	// List returns the owner's newest drafts first
	List(ctx context.Context, owner citizen.Owner) ([]Summary, error)
	// SetStatus moves the owner's draft from one status to another; it reports false when the draft had another status
	SetStatus(ctx context.Context, owner citizen.Owner, id, from, to string) (bool, error)
}

// Service is the drafts use case.
type Service struct {
	store     Store
	sealer    Sealer
	confirmed Confirmed
	check     func(name, value string) bool
	newID     func() (string, error)
}

// opened is the sealed payload of a draft.
type opened struct {
	Version int              `json:"version"`
	Values  map[string]Value `json:"field_values"`
	Missing []string         `json:"missing_fields"`
}

// NewService builds the service; every part is required.
func NewService(store Store, sealer Sealer, confirmed Confirmed, check func(name, value string) bool) (*Service, error) {
	if store == nil || sealer == nil || confirmed == nil || check == nil {
		return nil, errors.New("invalid drafts service dependencies")
	}

	return &Service{store: store, sealer: sealer, confirmed: confirmed, check: check, newID: newID}, nil
}

// Save checks the values, keeps the valid ones, and creates or updates the citizen's draft for the form.
func (s *Service) Save(ctx context.Context, owner citizen.Owner, request SaveRequest) (SaveResult, error) {
	if err := checkShape(request); err != nil {
		return SaveResult{}, err
	}

	// Confirmed values are loaded once, and only when a value claims to come from them
	var confirmed map[string]string
	for _, value := range request.Values {
		if value.Source == SourceDocument || value.Source == SourceProfile {
			values, err := s.confirmed.ConfirmedValues(ctx, owner)
			if err != nil {
				return SaveResult{}, ErrUnavailable
			}

			confirmed = values

			break
		}
	}

	names := make([]string, 0, len(request.Values))
	for name := range request.Values {
		names = append(names, name)
	}

	sort.Strings(names)

	kept := map[string]Value{}
	missing := append([]string{}, request.Missing...)
	errs := []FieldError{}
	for _, name := range names {
		value := request.Values[name]
		if code := s.refusal(name, value, confirmed); code != "" {
			errs = append(errs, FieldError{Field: name, Code: code})
			if !contains(missing, name) {
				missing = append(missing, name)
			}

			continue
		}

		kept[name] = value
	}

	id, reused, err := s.draftID(ctx, owner, request)
	if err != nil {
		return SaveResult{}, err
	}

	// A draft found by its form, not named, keeps the typed values the request does not replace
	if reused {
		carried, err := s.carried(ctx, owner, id, request.Values)
		if err != nil {
			return SaveResult{}, err
		}

		for name, value := range carried {
			kept[name] = value
			missing = without(missing, name)
		}
	}

	status := StatusIncomplete
	if len(missing) == 0 && len(errs) == 0 {
		status = StatusReady
	}

	plaintext, err := json.Marshal(opened{Version: 1, Values: kept, Missing: missing})
	if err != nil {
		return SaveResult{}, ErrUnavailable
	}

	sealed, err := s.sealer.Seal(plaintext, draftAAD(owner, id))
	if err != nil {
		return SaveResult{}, ErrUnavailable
	}

	draft := Sealed{ID: id, FormID: request.FormID, FormVersion: request.FormVersion, Status: status, Values: sealed}
	if err := s.store.Put(ctx, owner, draft); err != nil {
		return SaveResult{}, err
	}

	return SaveResult{DraftID: id, Status: status, Errors: errs}, nil
}

// Get returns one of the owner's drafts; another citizen's or an unknown ID is not found.
func (s *Service) Get(ctx context.Context, owner citizen.Owner, id string) (Draft, error) {
	if !draftIDPattern.MatchString(id) {
		return Draft{}, ErrNotFound
	}

	sealed, err := s.store.Get(ctx, owner, id)
	if err != nil {
		return Draft{}, err
	}

	plaintext, err := s.sealer.Open(sealed.Values, draftAAD(owner, id))
	if err != nil {
		return Draft{}, ErrUnavailable
	}

	var content opened
	if json.Unmarshal(plaintext, &content) != nil {
		return Draft{}, ErrUnavailable
	}

	if content.Values == nil {
		content.Values = map[string]Value{}
	}

	if content.Missing == nil {
		content.Missing = []string{}
	}

	return Draft{
		ID:          sealed.ID,
		FormID:      sealed.FormID,
		FormVersion: sealed.FormVersion,
		Status:      sealed.Status,
		Values:      content.Values,
		Missing:     content.Missing,
	}, nil
}

// List returns summaries of the owner's drafts; it opens no values.
func (s *Service) List(ctx context.Context, owner citizen.Owner) ([]Summary, error) {
	summaries, err := s.store.List(ctx, owner)
	if err != nil {
		return nil, err
	}

	if summaries == nil {
		summaries = []Summary{}
	}

	return summaries, nil
}

// MarkReviewed records the citizen's confirmation of a ready draft; a reviewed draft stays reviewed.
func (s *Service) MarkReviewed(ctx context.Context, owner citizen.Owner, id string) (string, error) {
	if !draftIDPattern.MatchString(id) {
		return "", ErrNotFound
	}

	sealed, err := s.store.Get(ctx, owner, id)
	if err != nil {
		return "", err
	}

	// Confirming twice is not an error, so a retried request gets the same answer
	if sealed.Status == StatusReviewed {
		return StatusReviewed, nil
	}

	if sealed.Status != StatusReady {
		return "", ErrNotReady
	}

	// The status check runs in the update, so a save in between makes this a conflict, not a stale confirmation
	moved, err := s.store.SetStatus(ctx, owner, id, StatusReady, StatusReviewed)
	if err != nil {
		return "", err
	}

	if !moved {
		return "", ErrConflict
	}

	return StatusReviewed, nil
}

// refusal returns the code for a value that must not be kept, or "" when it is fine.
func (s *Service) refusal(name string, value Value, confirmed map[string]string) string {
	if !validText(value.Value) {
		return CodeInvalidValue
	}

	switch value.Source {
	case SourceDocument, SourceProfile:
		if known, ok := confirmed[name]; !ok || known != value.Value {
			return CodeNotConfirmed
		}
	default:
		if !s.check(name, value.Value) {
			return CodeInvalidFormat
		}
	}

	return ""
}

// draftID picks the draft to write: the named one, the owner's draft for the form (reused), or a new one.
func (s *Service) draftID(ctx context.Context, owner citizen.Owner, request SaveRequest) (string, bool, error) {
	if request.DraftID != "" {
		existing, err := s.store.Get(ctx, owner, request.DraftID)
		if err != nil {
			return "", false, err
		}

		if existing.FormID != request.FormID {
			return "", false, ErrNotFound
		}

		return request.DraftID, false, nil
	}

	id, found, err := s.store.FindByForm(ctx, owner, request.FormID)
	if err != nil {
		return "", false, err
	}

	if found {
		return id, true, nil
	}

	id, err = s.newID()
	if err != nil {
		return "", false, ErrUnavailable
	}

	return id, false, nil
}

// carried returns the reused draft's typed values that the request does not replace and that still pass the checks.
func (s *Service) carried(ctx context.Context, owner citizen.Owner, id string, replaced map[string]Value) (map[string]Value, error) {
	existing, err := s.Get(ctx, owner, id)
	if err != nil {
		return nil, err
	}

	carried := map[string]Value{}
	for name, value := range existing.Values {
		if _, ok := replaced[name]; ok || len(replaced)+len(carried) >= maxValues {
			continue
		}

		// Document and profile values are not carried: the agent sends them fresh, only with the citizen's consent
		if value.Source != SourceCitizenInput || s.refusal(name, value, nil) != "" {
			continue
		}

		carried[name] = value
	}

	return carried, nil
}

// without returns items with every copy of item removed.
func without(items []string, item string) []string {
	kept := items[:0:0]
	for _, current := range items {
		if current != item {
			kept = append(kept, current)
		}
	}

	return kept
}

func checkShape(request SaveRequest) error {
	if !formIDPattern.MatchString(request.FormID) || !formVersionPattern.MatchString(request.FormVersion) {
		return ErrInvalid
	}

	if request.DraftID != "" && !draftIDPattern.MatchString(request.DraftID) {
		return ErrInvalid
	}

	if len(request.Values) > maxValues || len(request.Missing) > maxMissing {
		return ErrInvalid
	}

	for name, value := range request.Values {
		if !fieldNamePattern.MatchString(name) || !allowedSource(value.Source) {
			return ErrInvalid
		}
	}

	seen := map[string]bool{}
	for _, name := range request.Missing {
		if !fieldNamePattern.MatchString(name) || seen[name] {
			return ErrInvalid
		}

		seen[name] = true
	}

	return nil
}

func allowedSource(source string) bool {
	switch source {
	case SourceDocument, SourceProfile, SourceAccount, SourceCitizenInput:
		return true
	}

	return false
}

func validText(text string) bool {
	runes := utf8.RuneCountInString(text)
	if runes < 1 || runes > maxValueRunes || !utf8.ValidString(text) {
		return false
	}

	for _, r := range text {
		if unicode.IsControl(r) {
			return false
		}
	}

	return true
}

func contains(items []string, item string) bool {
	for _, candidate := range items {
		if candidate == item {
			return true
		}
	}

	return false
}

// draftAAD binds a draft to its owner and ID.
func draftAAD(owner citizen.Owner, id string) []byte {
	return fieldcrypt.AAD(aadVersion, "application_drafts", owner.Issuer, owner.Subject, id)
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
