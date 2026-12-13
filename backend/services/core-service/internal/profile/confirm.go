package profile

import (
	"context"
	"encoding/json"
	"errors"
	"sort"
	"strings"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

// ErrNothingToSave is returned when every decision is keep.
var ErrNothingToSave = errors.New("no field to save")

// ErrInvalidDecision is returned for a decision key that is not a candidate field; the key is never echoed.
var ErrInvalidDecision = errors.New("invalid decision")

// Decision is the citizen's choice for one field: accept, edit (with Value) or keep.
type Decision struct{ Action, Value string }

// ConfirmRequest is the review form: the profile revision it was read at and the decisions.
type ConfirmRequest struct {
	ProfileRevision int64
	Decisions       map[string]Decision
}

// ConfirmResult is the new profile revision and the fields that were saved.
type ConfirmResult struct {
	ProfileRevision int64
	SavedFields     []string
}

// Confirm saves the accepted and edited fields into the profile and marks the extraction confirmed.
func (s *Service) Confirm(ctx context.Context, owner citizen.Owner, id string, req ConfirmRequest) (ConfirmResult, error) {
	if !ValidID(id) {
		return ConfirmResult{}, ErrNotFound
	}

	extraction, err := s.extractions.GetExtraction(ctx, owner, id)
	if err != nil {
		return ConfirmResult{}, err
	}
	if extraction.Status != StatusCompleted {
		return ConfirmResult{}, ErrNotReady
	}

	result, err := s.openResult(extraction)
	if err != nil {
		return ConfirmResult{}, err
	}

	names := CandidateNames(extraction.DocumentType)
	for key := range req.Decisions {
		if !contains(names, key) {
			return ConfirmResult{}, ErrInvalidDecision
		}
	}

	if bad := badDecisions(req.Decisions); len(bad) > 0 {
		return ConfirmResult{}, &InvalidFieldsError{Fields: bad}
	}

	current, revision, err := s.openProfile(ctx, owner)
	if err != nil {
		return ConfirmResult{}, err
	}
	if revision != req.ProfileRevision {
		return ConfirmResult{}, ErrProfileChanged
	}

	// Apply each accept or edit on top of the current profile
	now := s.now()
	final := current.Fields
	var changed, invalid []string

	for _, name := range names {
		if !SavedToProfile(name) {
			continue
		}

		decision, ok := req.Decisions[name]
		if !ok || decision.Action == "keep" {
			continue
		}

		candidate := result.Fields[name].Value
		value, edited := "", false
		switch decision.Action {
		case "accept":
			if candidate != nil {
				value = *candidate
			}
		case "edit":
			value = strings.TrimSpace(decision.Value)
			edited = candidate == nil || value != *candidate
		}

		if value == "" {
			invalid = append(invalid, name)
			continue
		}

		final[name] = ProfileField{
			Value: value, Source: SourceDocument, DocumentType: extraction.DocumentType, ExtractionID: id,
			Edited: edited, ConfirmedAt: now.UTC(),
		}
		changed = append(changed, name)
	}

	if len(invalid) > 0 {
		return ConfirmResult{}, &InvalidFieldsError{Fields: invalid}
	}
	if len(changed) == 0 {
		return ConfirmResult{}, ErrNothingToSave
	}

	if bad := CheckProfile(final, changed, now); len(bad) > 0 {
		return ConfirmResult{}, &InvalidFieldsError{Fields: bad}
	}

	plain, err := json.Marshal(Profile{Version: 1, Fields: final})
	if err != nil {
		return ConfirmResult{}, ErrUnavailable
	}

	sealed, err := s.sealer.Seal(plain, profileAAD(owner))
	if err != nil {
		return ConfirmResult{}, ErrUnavailable
	}

	newRevision, err := s.profiles.Confirm(ctx, owner, id, req.ProfileRevision, sealed)
	if err != nil {
		return ConfirmResult{}, err
	}

	return ConfirmResult{ProfileRevision: newRevision, SavedFields: changed}, nil
}

// badDecisions returns the sorted candidate names whose decision is not allowed.
func badDecisions(decisions map[string]Decision) []string {
	var bad []string

	for name, decision := range decisions {
		validAction := decision.Action == "accept" || decision.Action == "edit" || decision.Action == "keep"
		if !SavedToProfile(name) || !validAction || (decision.Action != "edit" && decision.Value != "") {
			bad = append(bad, name)
		}
	}

	sort.Strings(bad)

	return bad
}
