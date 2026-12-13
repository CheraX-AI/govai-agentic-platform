package profile

import (
	"encoding/json"
	"errors"
	"strings"
	"testing"
)

// resultMap builds a valid result for a document type as plain maps, so tests can break one part.
func resultMap(documentType string) map[string]any {
	fields := map[string]any{}
	for _, name := range CandidateNames(documentType) {
		fields[name] = map[string]any{"value": nil, "confidence": "low", "origin": nil, "side": nil}
	}

	fields["full_name"] = map[string]any{"value": "Test Citizen Sample", "confidence": "high", "origin": "ocr_label", "side": "front"}

	result := map[string]any{"version": 1, "document_type": documentType, "nic_format": nil, "fields": fields, "issues": []string{"gender_missing"}}
	if documentType == DocumentNIC {
		fields["nic_number"] = map[string]any{"value": "199013700000", "confidence": "high", "origin": "ocr_label", "side": "front"}
		result["nic_format"] = "new"
	}

	return result
}

func encode(t *testing.T, value any) []byte {
	t.Helper()

	data, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}

	return data
}

func TestDecodeResultAcceptsValidResults(t *testing.T) {
	for _, documentType := range []string{DocumentNIC, DocumentBirthCertificate} {
		out, err := DecodeResult(encode(t, resultMap(documentType)), documentType)
		if err != nil || !strings.Contains(string(out), "Test Citizen Sample") {
			t.Errorf("%s: err = %v", documentType, err)
		}
	}
}

func TestDecodeResultRefusals(t *testing.T) {
	field := func(r map[string]any, name string) map[string]any {
		return r["fields"].(map[string]any)[name].(map[string]any)
	}

	cases := map[string]struct {
		documentType string
		change       func(map[string]any)
		raw          func([]byte) []byte
	}{
		"unknown top-level key": {DocumentNIC, func(r map[string]any) { r["extra"] = 1 }, nil},
		"unknown field name":    {DocumentNIC, func(r map[string]any) { r["fields"].(map[string]any)["salary"] = field(r, "full_name") }, nil},
		"missing field name":    {DocumentNIC, func(r map[string]any) { delete(r["fields"].(map[string]any), "gender") }, nil},
		"wrong document type":   {DocumentNIC, func(r map[string]any) { r["document_type"] = DocumentBirthCertificate }, nil},
		"wrong version":         {DocumentNIC, func(r map[string]any) { r["version"] = 2 }, nil},
		"value 301 runes":       {DocumentNIC, func(r map[string]any) { field(r, "full_name")["value"] = strings.Repeat("\u00e9", 301) }, nil},
		"empty value":           {DocumentNIC, func(r map[string]any) { field(r, "full_name")["value"] = "" }, nil},
		"control character":     {DocumentNIC, func(r map[string]any) { field(r, "full_name")["value"] = "Test\x07Citizen" }, nil},
		"origin with null value": {DocumentNIC, func(r map[string]any) {
			field(r, "gender")["origin"] = "model"
		}, nil},
		"value without origin": {DocumentNIC, func(r map[string]any) { field(r, "full_name")["origin"] = nil }, nil},
		"bad confidence":       {DocumentNIC, func(r map[string]any) { field(r, "full_name")["confidence"] = "certain" }, nil},
		"back on certificate":  {DocumentBirthCertificate, func(r map[string]any) { field(r, "full_name")["side"] = "back" }, nil},
		"bad issue code":       {DocumentNIC, func(r map[string]any) { r["issues"] = []string{"Bad Code"} }, nil},
		"duplicate issue":      {DocumentNIC, func(r map[string]any) { r["issues"] = []string{"a_b", "a_b"} }, nil},
		"nic format on BC":     {DocumentBirthCertificate, func(r map[string]any) { r["nic_format"] = "new" }, nil},
		"bad nic format":       {DocumentNIC, func(r map[string]any) { r["nic_format"] = "middle" }, nil},
		"trailing JSON":        {DocumentNIC, func(map[string]any) {}, func(b []byte) []byte { return append(b, []byte(` {}`)...) }},
	}

	for name, tc := range cases {
		result := resultMap(tc.documentType)
		tc.change(result)
		data := encode(t, result)
		if tc.raw != nil {
			data = tc.raw(data)
		}

		if _, err := DecodeResult(data, tc.documentType); !errors.Is(err, ErrInvalidResult) {
			t.Errorf("%s: err = %v, want ErrInvalidResult", name, err)
		}
	}
}

func TestDecodeResultRefusesTooManyIssues(t *testing.T) {
	result := resultMap(DocumentNIC)
	var issues []string
	for i := 0; i < 31; i++ {
		issues = append(issues, "issue_"+strings.Repeat("a", i%5)+string(rune('a'+i%26))+string(rune('a'+i/26)))
	}
	result["issues"] = issues

	if _, err := DecodeResult(encode(t, result), DocumentNIC); !errors.Is(err, ErrInvalidResult) {
		t.Errorf("err = %v", err)
	}
}

func TestDecodeResultRefusesNotJSON(t *testing.T) {
	if _, err := DecodeResult([]byte("nope"), DocumentNIC); !errors.Is(err, ErrInvalidResult) {
		t.Errorf("err = %v", err)
	}
}
