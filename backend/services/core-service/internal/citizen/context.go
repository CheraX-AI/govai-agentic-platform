package citizen

import "context"

// Scopes a citizen ticket grants; core-service mints all of them for one chat.
const (
	ScopeProfileRead   = "profile:read"
	ScopeDocumentsRead = "documents:read"
	ScopeDraftsRead    = "drafts:read"
	ScopeDraftsWrite   = "drafts:write"
)

// TicketScopes lists every scope in a fresh slice.
func TicketScopes() []string {
	return []string{ScopeProfileRead, ScopeDocumentsRead, ScopeDraftsRead, ScopeDraftsWrite}
}

type ownerKey struct{}

// WithOwner carries the owner a verified ticket names to the internal handlers.
func WithOwner(ctx context.Context, owner Owner) context.Context {
	return context.WithValue(ctx, ownerKey{}, owner)
}

// OwnerFrom returns the owner set by WithOwner.
func OwnerFrom(ctx context.Context) (Owner, bool) {
	owner, ok := ctx.Value(ownerKey{}).(Owner)

	return owner, ok && owner.Issuer != "" && owner.Subject != ""
}
