// Package profile builds the citizen's application profile from confirmed NIC and birth certificate extractions.
package profile

import (
	"errors"
	"fmt"
	"io"
	"log/slog"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/fieldcrypt"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

// Document types, extraction statuses, image sides and profile field sources.
const (
	DocumentNIC              = "nic"
	DocumentBirthCertificate = "birth_certificate"

	StatusStored     = "stored"
	StatusPending    = "pending"
	StatusProcessing = "processing"
	StatusCompleted  = "completed"
	StatusFailed     = "failed"
	StatusConfirmed  = "confirmed"
	StatusDiscarded  = "discarded"

	SideFront = "front"
	SideBack  = "back"

	SourceDocument     = "document"
	SourceCitizenInput = "citizen_input"
)

const (
	aadVersion = "govai-core-v1"
	redacted   = "[REDACTED]"
)

// Errors never hold values; storage errors are mapped to these before they leave pgstore.
var (
	ErrNotFound       = errors.New("extraction not found")
	ErrExtractionOpen = errors.New("an extraction of this document type is already open")
	ErrNotReady       = errors.New("extraction is not ready for this action")
	ErrProfileChanged = errors.New("profile changed since it was read")
	ErrUnavailable    = errors.New("profile storage unavailable")
	ErrDisabled       = errors.New("document extraction is disabled")
)

// Extraction is one stored extraction; SealedResult is set only when it is completed.
type Extraction struct {
	ID, DocumentType, Status, FailureCode string
	Owner                                 citizen.Owner
	Attempts                              int
	SealedResult                          []byte
	CreatedAt, ExpiresAt                  time.Time
}

// SealedImage is one encrypted document image.
type SealedImage struct {
	Side   string
	Sealed []byte
}

// NewExtraction is what an upload stores: the row and its sealed images.
type NewExtraction struct {
	ID, DocumentType, ConsentVersion string
	Owner                            citizen.Owner
	Status                           string // Status is stored or pending
	ExpiresAt                        time.Time
	Images                           []SealedImage
}

// Job is an extraction claimed by a runner.
type Job struct {
	ID, DocumentType string
	Owner            citizen.Owner
	Attempts         int
}

// SealedProfile is the encrypted profile and its revision.
type SealedProfile struct {
	Sealed   []byte
	Revision int64
}

// ProfileField is one confirmed value; plain values exist only after Open and are never logged.
type ProfileField struct {
	Value        string    `json:"value"`
	Source       string    `json:"source"`
	DocumentType string    `json:"document_type,omitempty"`
	ExtractionID string    `json:"extraction_id,omitempty"`
	Edited       bool      `json:"edited"`
	ConfirmedAt  time.Time `json:"confirmed_at"`
}

// Profile is the citizen's confirmed application profile.
type Profile struct {
	Version int                     `json:"version"`
	Fields  map[string]ProfileField `json:"fields"`
}

// Format hides the value when it is printed with fmt.
func (ProfileField) Format(output fmt.State, _ rune) { _, _ = io.WriteString(output, redacted) }

// LogValue hides the value when it is written to a slog log.
func (ProfileField) LogValue() slog.Value { return slog.StringValue(redacted) }

// Format hides the profile when it is printed with fmt.
func (Profile) Format(output fmt.State, _ rune) { _, _ = io.WriteString(output, redacted) }

// LogValue hides the profile when it is written to a slog log.
func (Profile) LogValue() slog.Value { return slog.StringValue(redacted) }

// imageAAD binds an image to its owner, extraction and side.
func imageAAD(owner citizen.Owner, id, side string) []byte {
	return fieldcrypt.AAD(aadVersion, "document_images", owner.Issuer, owner.Subject, id, side)
}

// resultAAD binds an extraction result to its owner and extraction.
func resultAAD(owner citizen.Owner, id string) []byte {
	return fieldcrypt.AAD(aadVersion, "document_extractions", owner.Issuer, owner.Subject, id)
}

// profileAAD binds the profile to its owner.
func profileAAD(owner citizen.Owner) []byte {
	return fieldcrypt.AAD(aadVersion, "citizen_personal_details", owner.Issuer, owner.Subject, "")
}
