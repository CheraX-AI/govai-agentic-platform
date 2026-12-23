package handler

import (
	"context"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"
	"time"
)

// ErrDetailsNotFound means the citizen has no registered profile to read.
var ErrDetailsNotFound = errors.New("citizen details not found")

// CitizenDetailsLookup returns one citizen's profile values by form field name; it never takes a value from the caller.
type CitizenDetailsLookup func(ctx context.Context, issuer, subject string) (map[string]string, error)

const (
	maxDetailsRequestBytes = 1024
	detailsTimeout         = 5 * time.Second
)

// detailsRequest names the citizen core-service already verified; unknown keys are refused.
type detailsRequest struct {
	Issuer  string `json:"issuer"`
	Subject string `json:"subject"`
}

// NewCitizenDetailsHandler serves core-service's internal read of a citizen's profile address and registered mobile.
func NewCitizenDetailsHandler(token string, lookup CitizenDetailsLookup) (http.Handler, error) {
	if len(token) < 32 || lookup == nil {
		return nil, errors.New("invalid citizen details handler")
	}

	expected := sha256.Sum256([]byte("Bearer " + token))
	gate := make(chan struct{}, 4)

	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		if r.Method != http.MethodPost {
			w.WriteHeader(http.StatusMethodNotAllowed)
			return
		}

		// Service-to-service only: TLS, no browser origin, exactly the shared token
		supplied := sha256.Sum256([]byte(r.Header.Get("Authorization")))
		if r.TLS == nil || r.Header.Get("Origin") != "" || len(r.Header.Values("Authorization")) != 1 ||
			subtle.ConstantTimeCompare(supplied[:], expected[:]) != 1 {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}

		media, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
		if err != nil || media != "application/json" || r.URL.RawQuery != "" {
			w.WriteHeader(http.StatusBadRequest)
			return
		}

		request, ok := readDetailsRequest(r.Body)
		if !ok {
			w.WriteHeader(http.StatusBadRequest)
			return
		}

		select {
		case gate <- struct{}{}:
			defer func() { <-gate }()
		default:
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}

		ctx, cancel := context.WithTimeout(r.Context(), detailsTimeout)
		defer cancel()
		fields, err := lookup(ctx, request.Issuer, request.Subject)
		w.Header().Set("Content-Type", "application/json")
		switch {
		case errors.Is(err, ErrDetailsNotFound):
			w.WriteHeader(http.StatusNotFound)
			_, _ = w.Write([]byte(`{"code":"not_found"}`))
		case err != nil:
			w.WriteHeader(http.StatusServiceUnavailable)
			_, _ = w.Write([]byte(`{"code":"unavailable"}`))
		default:
			body, _ := json.Marshal(map[string]any{"fields": fields})
			_, _ = w.Write(body)
		}
	}), nil
}

func readDetailsRequest(body io.Reader) (detailsRequest, bool) {
	var request detailsRequest
	decoder := json.NewDecoder(io.LimitReader(body, maxDetailsRequestBytes))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&request) != nil || decoder.More() {
		return detailsRequest{}, false
	}

	if request.Issuer == "" || request.Subject == "" || len(request.Issuer) > 255 || len(request.Subject) > 255 {
		return detailsRequest{}, false
	}

	return request, true
}
