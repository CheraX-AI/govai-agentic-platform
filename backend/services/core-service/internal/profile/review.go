package profile

import (
	"context"
	"encoding/json"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

// CandidateView is what the agent read for one field.
type CandidateView struct {
	Value      *string
	Confidence string
	Origin     *string
}

// FieldReview is one candidate next to the profile's current value.
type FieldReview struct {
	Name           string
	SavedToProfile bool
	Candidate      CandidateView
	Current        *ProfileField
	Conflict       bool
}

// Review is an extraction with its fields; Fields is empty unless the status is completed.
type Review struct {
	Status          Status
	Issues          []string
	ProfileRevision int64
	Fields          []FieldReview
}

// Review returns the extraction and, once completed, its candidates beside the current profile.
func (s *Service) Review(ctx context.Context, owner citizen.Owner, id string) (Review, error) {
	if !ValidID(id) {
		return Review{}, ErrNotFound
	}

	extraction, err := s.extractions.GetExtraction(ctx, owner, id)
	if err != nil {
		return Review{}, err
	}

	review := Review{Status: statusOf(extraction), Fields: []FieldReview{}}
	if extraction.Status != StatusCompleted {
		return review, nil
	}

	result, err := s.openResult(extraction)
	if err != nil {
		return Review{}, err
	}

	current, revision, err := s.openProfile(ctx, owner)
	if err != nil {
		return Review{}, err
	}

	review.Issues = result.Issues
	review.ProfileRevision = revision

	for _, name := range CandidateNames(extraction.DocumentType) {
		candidate := result.Fields[name]
		field := FieldReview{
			Name:           name,
			SavedToProfile: SavedToProfile(name),
			Candidate:      CandidateView{Value: candidate.Value, Confidence: candidate.Confidence, Origin: candidate.Origin},
		}

		if saved, ok := current.Fields[name]; ok {
			copied := saved
			field.Current = &copied
			field.Conflict = candidate.Value != nil && *candidate.Value != saved.Value
		}

		review.Fields = append(review.Fields, field)
	}

	return review, nil
}

// Profile returns the citizen's confirmed profile and its revision; empty and 0 when there is none.
func (s *Service) Profile(ctx context.Context, owner citizen.Owner) (Profile, int64, error) {
	return s.openProfile(ctx, owner)
}

func (s *Service) openResult(extraction Extraction) (extractionResult, error) {
	var result extractionResult

	plain, err := s.sealer.Open(extraction.SealedResult, resultAAD(extraction.Owner, extraction.ID))
	if err != nil || json.Unmarshal(plain, &result) != nil {
		return extractionResult{}, ErrUnavailable
	}

	return result, nil
}

func (s *Service) openProfile(ctx context.Context, owner citizen.Owner) (Profile, int64, error) {
	sealed, found, err := s.profiles.GetProfile(ctx, owner)
	if err != nil {
		return Profile{}, 0, err
	}

	if !found {
		return Profile{Version: 1, Fields: map[string]ProfileField{}}, 0, nil
	}

	var current Profile
	plain, err := s.sealer.Open(sealed.Sealed, profileAAD(owner))
	if err != nil || json.Unmarshal(plain, &current) != nil {
		return Profile{}, 0, ErrUnavailable
	}

	if current.Fields == nil {
		current.Fields = map[string]ProfileField{}
	}

	return current, sealed.Revision, nil
}
