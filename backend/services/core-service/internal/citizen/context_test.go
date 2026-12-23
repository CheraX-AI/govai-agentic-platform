package citizen

import (
	"context"
	"testing"
)

func TestOwnerRoundTripsThroughTheContext(t *testing.T) {
	owner, err := NewOwner("https://issuer.example.test", "subject-1")
	if err != nil {
		t.Fatal(err)
	}

	got, ok := OwnerFrom(WithOwner(context.Background(), owner))
	if !ok || got != owner {
		t.Fatal("the owner did not round trip")
	}
}

func TestOwnerIsMissingFromAnEmptyContext(t *testing.T) {
	if _, ok := OwnerFrom(context.Background()); ok {
		t.Fatal("an empty context has no owner")
	}

	if _, ok := OwnerFrom(WithOwner(context.Background(), Owner{})); ok {
		t.Fatal("an empty owner is not an owner")
	}
}

func TestTicketScopesReturnsAFreshSlice(t *testing.T) {
	scopes := TicketScopes()
	scopes[0] = "changed"

	if TicketScopes()[0] != ScopeProfileRead || len(TicketScopes()) != 4 {
		t.Fatal("scopes must be a fresh slice of four")
	}
}
