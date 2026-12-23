package authdetails

import (
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

// SourceProfile marks a value the citizen saved on the Profile page or at registration.
const SourceProfile = "profile"

// Merge adds profile values for fields the core profile lacks; a value confirmed from a document always wins.
func Merge(current profile.Profile, details map[string]string) profile.Profile {
	merged := profile.Profile{Version: current.Version, Fields: make(map[string]profile.ProfileField, len(current.Fields)+len(details))}
	for name, field := range current.Fields {
		merged.Fields[name] = field
	}

	for name, value := range details {
		if existing, ok := merged.Fields[name]; ok && existing.Value != "" {
			continue
		}

		merged.Fields[name] = profile.ProfileField{Value: value, Source: SourceProfile}
	}

	return merged
}
