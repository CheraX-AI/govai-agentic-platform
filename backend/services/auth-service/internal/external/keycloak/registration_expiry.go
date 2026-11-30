package keycloak

import (
	"context"
	"encoding/json"
	"net/http"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/registration"
)

var _ registration.ExpiryAdmin = (*Admin)(nil)

// Opt-in uses only the versioned, transactional provider; never REST DELETE.
func (a *Admin) SupportsSafeExpiry() bool { return a.cfg.ConditionalExpiry }

func (a *Admin) expiryURL() string {
	return a.cfg.BaseURL + "/realms/" + a.cfg.Realm + "/govai-registration-expiry"
}

func (a *Admin) CheckExpirySupport(ctx context.Context) error {
	if !a.SupportsSafeExpiry() {
		return failure(registration.AdminInvalid, false)
	}
	body, _, err := a.call(ctx, http.MethodGet, a.expiryURL(), nil, http.StatusOK, false)
	if err != nil {
		return err
	}
	var result struct {
		Protocol      string `json:"protocol"`
		Transactional bool   `json:"transactional"`
	}
	if json.Unmarshal(body, &result) != nil || result.Protocol != "govai-registration-expiry-v1" || !result.Transactional {
		return failure(registration.AdminUpstream, false)
	}
	return nil
}

// The final check/removal uses one provider transaction. There is no REST fallback.
func (a *Admin) DeleteUnverifiedOwned(ctx context.Context, subject, operation string) (bool, error) {
	if !a.SupportsSafeExpiry() || !segment.MatchString(subject) || !segment.MatchString(operation) {
		return false, failure(registration.AdminInvalid, false)
	}
	payload, _ := json.Marshal(map[string]string{"operation_id": operation})
	body, _, err := a.call(ctx, http.MethodPost, a.expiryURL()+"/users/"+subject+"/expire", payload, http.StatusOK, false)
	if err != nil {
		return false, err
	}
	var result struct {
		Status string `json:"status"`
	}
	if json.Unmarshal(body, &result) != nil {
		return false, failure(registration.AdminUpstream, true)
	}
	switch result.Status {
	case "deleted":
		return true, nil
	case "verified", "not_due":
		return false, nil
	default:
		return false, failure(registration.AdminUpstream, true)
	}
}
