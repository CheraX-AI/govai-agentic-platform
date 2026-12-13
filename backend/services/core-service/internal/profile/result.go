package profile

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"regexp"
	"unicode"
	"unicode/utf8"
)

// ErrInvalidResult is returned when the agent's answer does not match contract C1 v1; it never holds values.
var ErrInvalidResult = errors.New("invalid extraction result")

const (
	maxValueRunes = 300
	maxIssues     = 30
)

var issuePattern = regexp.MustCompile(`^[a-z][a-z0-9_]{0,63}$`)

// CandidateNames lists the candidate fields of a document type, in the agent's order.
func CandidateNames(documentType string) []string {
	switch documentType {
	case DocumentNIC:
		return []string{"nic_number", "full_name", "date_of_birth", "gender", "place_of_birth", "address_line_1", "address_line_2", "date_of_issue"}
	case DocumentBirthCertificate:
		return []string{"full_name", "date_of_birth", "gender", "place_of_birth", "father_full_name", "mother_full_name", "certificate_number", "registration_district", "date_of_registration"}
	}

	return nil
}

// candidate is one field of the agent's result.
type candidate struct {
	Value      *string `json:"value"`
	Confidence string  `json:"confidence"`
	Origin     *string `json:"origin"`
	Side       *string `json:"side"`
}

// extractionResult is contract C1 v1.
type extractionResult struct {
	Version      int                  `json:"version"`
	DocumentType string               `json:"document_type"`
	NICFormat    *string              `json:"nic_format"`
	Fields       map[string]candidate `json:"fields"`
	Issues       []string             `json:"issues"`
}

// DecodeResult strictly checks the agent's JSON and returns it re-encoded as canonical bytes to seal.
func DecodeResult(data []byte, documentType string) ([]byte, error) {
	var result extractionResult

	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&result); err != nil {
		return nil, ErrInvalidResult
	}

	// Trailing data after the object is refused
	if _, err := decoder.Token(); !errors.Is(err, io.EOF) {
		return nil, ErrInvalidResult
	}

	if !resultValid(result, documentType) {
		return nil, ErrInvalidResult
	}

	canonical, err := json.Marshal(result)
	if err != nil {
		return nil, ErrInvalidResult
	}

	return canonical, nil
}

func resultValid(result extractionResult, documentType string) bool {
	names := CandidateNames(documentType)
	if names == nil || result.Version != 1 || result.DocumentType != documentType || len(result.Fields) != len(names) {
		return false
	}

	// Exactly the candidate names, each valid
	for _, name := range names {
		field, ok := result.Fields[name]
		if !ok || !candidateValid(field, documentType) {
			return false
		}
	}

	// The NIC format belongs to a NIC only
	if result.NICFormat != nil {
		if documentType != DocumentNIC || (*result.NICFormat != "old" && *result.NICFormat != "new") {
			return false
		}
	}

	if len(result.Issues) > maxIssues {
		return false
	}

	seen := map[string]bool{}
	for _, issue := range result.Issues {
		if !issuePattern.MatchString(issue) || seen[issue] {
			return false
		}
		seen[issue] = true
	}

	return true
}

func candidateValid(field candidate, documentType string) bool {
	if field.Confidence != "high" && field.Confidence != "medium" && field.Confidence != "low" {
		return false
	}

	if field.Side != nil {
		if (*field.Side != SideFront && *field.Side != SideBack) || (documentType == DocumentBirthCertificate && *field.Side == SideBack) {
			return false
		}
	}

	// Origin is present exactly when there is a value
	if (field.Value == nil) != (field.Origin == nil) {
		return false
	}

	if field.Origin != nil && *field.Origin != "ocr_label" && *field.Origin != "model" {
		return false
	}

	if field.Value != nil && !valueValid(*field.Value) {
		return false
	}

	return true
}

func valueValid(value string) bool {
	count := utf8.RuneCountInString(value)
	if !utf8.ValidString(value) || count < 1 || count > maxValueRunes {
		return false
	}

	for _, r := range value {
		if unicode.IsControl(r) {
			return false
		}
	}

	return true
}
