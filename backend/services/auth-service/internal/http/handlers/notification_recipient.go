package handler

import (
	"context"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"mime"
	"net/http"
	"net/mail"
	"regexp"
	"strings"
	"time"
)

var ErrRecipientIneligible = errors.New("notification recipient unavailable for event owner")

type NotificationRecipientLookup func(context.Context, string, string, string) (string, error)

var recipientEventID = regexp.MustCompile(
	`^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`,
)
var recipientSubject = regexp.MustCompile(`^[A-Za-z0-9_-]{1,128}$`)

// NewNotificationRecipientHandler exposes only an explicitly authorized service lookup.
// Authentication precedes JSON parsing, storage access and identity-provider access.

func NewNotificationRecipientHandler(
	token, issuer string,
	lookup NotificationRecipientLookup,
) (http.Handler, error) {
	if len(token) < 32 || len(token) > 256 || issuer == "" || lookup == nil {
		return nil, errors.New("invalid notification recipient endpoint settings")
	}
	for _, c := range token {
		if c < 33 || c > 126 {
			return nil, errors.New("invalid notification recipient endpoint settings")
		}
	}
	expected := sha256.Sum256([]byte("Bearer " + token))
	gate := make(chan struct{}, 2)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Pragma", "no-cache")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		if r.Method != http.MethodPost {
			w.WriteHeader(http.StatusMethodNotAllowed)
			return
		}
		supplied := sha256.Sum256([]byte(r.Header.Get("Authorization")))
		if r.TLS == nil || r.Header.Get("Origin") != "" ||
			len(r.Header.Values("Authorization")) != 1 ||
			subtle.ConstantTimeCompare(supplied[:], expected[:]) != 1 {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		media, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
		if err != nil || media != "application/json" || r.URL.RawQuery != "" {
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
		fields, status := recoveryObject(
			http.MaxBytesReader(w, r.Body, 4096), "event_id", "issuer", "subject",
		)
		var input struct {
			EventID string `json:"event_id"`
			Issuer  string `json:"issuer"`
			Subject string `json:"subject"`
		}
		input.EventID = fields["event_id"]
		input.Issuer = fields["issuer"]
		input.Subject = fields["subject"]
		validIdentity := input.Issuer == issuer &&
			recipientEventID.MatchString(input.EventID) &&
			recipientSubject.MatchString(input.Subject)
		if status != 0 || !validIdentity {
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 8*time.Second)
		defer cancel()
		email, err := lookup(ctx, input.EventID, input.Issuer, input.Subject)
		if errors.Is(err, ErrRecipientIneligible) {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		if err != nil {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		address, err := mail.ParseAddress(email)
		valid := err == nil && address.Address == email && len(email) <= 254 &&
			!strings.ContainsAny(email, "\r\n")
		for _, c := range email {
			if c < 33 || c > 126 {
				valid = false
			}
		}
		if !valid {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).
			Encode(map[string]string{
				"event_id": input.EventID,
				"issuer":   input.Issuer,
				"subject":  input.Subject,
				"email":    email,
			})
	}), nil
}
