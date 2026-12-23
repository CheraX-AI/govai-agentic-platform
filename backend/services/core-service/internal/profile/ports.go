package profile

import (
	"context"
	"fmt"
	"io"
	"log/slog"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

// Sealer encrypts and decrypts values bound to their place by AAD; fieldcrypt.Ring implements it.
type Sealer interface {
	Seal(plaintext, aad []byte) ([]byte, error)
	Open(sealed, aad []byte) ([]byte, error)
}

// Image is one decrypted JPEG sent to the agent; it never prints its bytes.
type Image struct {
	Side string
	JPEG []byte
}

// Format hides the image when it is printed with fmt.
func (Image) Format(output fmt.State, _ rune) { _, _ = io.WriteString(output, "[REDACTED]") }

// LogValue hides the image when it is written to a slog log.
func (Image) LogValue() slog.Value { return slog.StringValue("[REDACTED]") }

// Extractor asks the agent to read images and returns the canonical-JSON result.
type Extractor interface {
	Extract(ctx context.Context, requestID, documentType string, images []Image) ([]byte, error)
}

// ExtractorError is a failed extraction call; Code is a fixed failure code.
type ExtractorError struct {
	Code      string
	Retryable bool
}

func (e *ExtractorError) Error() string { return "extraction call failed: " + e.Code }

// Clock returns the current time.
type Clock func() time.Time

// ExtractionStore is the citizen-facing storage of extractions; every call is scoped to the owner.
type ExtractionStore interface {
	CreateExtraction(ctx context.Context, e NewExtraction) error                           // ErrExtractionOpen
	GetExtraction(ctx context.Context, owner citizen.Owner, id string) (Extraction, error) // ErrNotFound
	ListExtractions(ctx context.Context, owner citizen.Owner, limit int) ([]Extraction, error)
	GetImage(ctx context.Context, owner citizen.Owner, id, side string) ([]byte, error)   // ErrNotFound
	Discard(ctx context.Context, owner citizen.Owner, id string) error                    // ErrNotFound, ErrNotReady
	Execute(ctx context.Context, owner citizen.Owner, id string, expires time.Time) error // ErrNotFound, ErrNotReady
}

// JobStore is the runner's storage; the ids it uses came from a claim.
type JobStore interface {
	ClaimNext(ctx context.Context) (Job, bool, error)
	LoadImages(ctx context.Context, id string) ([]SealedImage, error)
	Complete(ctx context.Context, id string, sealedResult []byte) error
	Retry(ctx context.Context, id string, next time.Time) error
	Fail(ctx context.Context, id, code string) error
	ReclaimStale(ctx context.Context, claimedBefore time.Time, maxAttempts int) (int, error)
	ExpireOpen(ctx context.Context, now time.Time) (int, error)
}

// ProfileStore reads and updates the citizen's sealed profile.
type ProfileStore interface {
	GetProfile(ctx context.Context, owner citizen.Owner) (SealedProfile, bool, error)
	Confirm(ctx context.Context, owner citizen.Owner, id string, expectedRevision int64, sealedProfile []byte) (int64, error)
}
