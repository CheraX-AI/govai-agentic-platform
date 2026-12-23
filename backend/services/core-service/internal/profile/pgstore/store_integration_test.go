//go:build integration

package pgstore

import (
	"bytes"
	"context"
	"crypto/rand"
	"errors"
	"fmt"
	"net/url"
	"os"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/database"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

// Run against a local server where internal/database/setup/create_database.sql has created the roles:
//
//	CORE_TEST_ADMIN_DATABASE_URL=postgres://postgres:...@127.0.0.1:5432/postgres?sslmode=disable \
//	  go test -tags integration ./internal/profile/pgstore/

// newID returns a random UUID text.
func newID(t *testing.T) string {
	t.Helper()

	b := make([]byte, 16)
	if _, err := rand.Read(b); err != nil {
		t.Fatal(err)
	}
	b[6] = b[6]&0x0f | 0x40
	b[8] = b[8]&0x3f | 0x80

	return fmt.Sprintf("%x-%x-%x-%x-%x", b[0:4], b[4:6], b[6:8], b[8:10], b[10:])
}

// testPools returns a migrated throwaway database as an admin pool and a pool whose connections run as govai_core_app.
func testPools(t *testing.T) (context.Context, *pgxpool.Pool, *Store) {
	t.Helper()

	dsn := os.Getenv("CORE_TEST_ADMIN_DATABASE_URL")
	if dsn == "" {
		t.Skip("CORE_TEST_ADMIN_DATABASE_URL is not set")
	}

	ctx, cancel := context.WithTimeout(context.Background(), time.Minute)
	t.Cleanup(cancel)

	admin, err := database.Open(ctx, dsn)
	if err != nil {
		t.Fatal("admin connection failed")
	}
	t.Cleanup(admin.Close)

	name := "govai_core_test_" + strings.ReplaceAll(newID(t)[:13], "-", "")
	if _, err := admin.Exec(ctx, "CREATE DATABASE "+pgx.Identifier{name}.Sanitize()); err != nil {
		t.Fatal("cannot create a test database")
	}

	u, _ := url.Parse(dsn)
	u.Path = "/" + name
	owner, err := database.Open(ctx, u.String())
	if err != nil {
		t.Fatal("test database connection failed")
	}
	if err := database.Migrate(ctx, owner); err != nil {
		t.Fatal("migration failed")
	}

	// Every connection acts as the runtime role, like production
	config, err := pgxpool.ParseConfig(u.String())
	if err != nil {
		t.Fatal(err)
	}
	config.AfterConnect = func(ctx context.Context, conn *pgx.Conn) error {
		_, err := conn.Exec(ctx, "SET ROLE govai_core_app")
		return err
	}
	app, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		t.Fatal("runtime connection failed")
	}

	t.Cleanup(func() {
		app.Close()
		owner.Close()
		_, _ = admin.Exec(context.Background(), "DROP DATABASE "+pgx.Identifier{name}.Sanitize()+" WITH (FORCE)")
	})

	return ctx, app, New(app)
}

func owner(t *testing.T, subject string) citizen.Owner {
	t.Helper()

	o, err := citizen.NewOwner("https://issuer.example.test", subject)
	if err != nil {
		t.Fatal(err)
	}

	return o
}

func blob(size int) []byte { return bytes.Repeat([]byte{9}, size) }

func create(t *testing.T, ctx context.Context, store *Store, o citizen.Owner, documentType string) string {
	t.Helper()

	id := newID(t)
	err := store.CreateExtraction(ctx, profile.NewExtraction{
		ID: id, DocumentType: documentType, ConsentVersion: "extraction-consent-v1", Owner: o,
		ExpiresAt: time.Now().Add(time.Hour),
		Images:    []profile.SealedImage{{Side: "front", Sealed: blob(40)}, {Side: "back", Sealed: blob(40)}},
	})
	if err != nil {
		t.Fatalf("CreateExtraction() = %v", err)
	}

	return id
}

// complete claims the next job and stores a result for it.
func complete(t *testing.T, ctx context.Context, store *Store) profile.Job {
	t.Helper()

	job, ok, err := store.ClaimNext(ctx)
	if err != nil || !ok {
		t.Fatalf("ClaimNext() = %v, %v", ok, err)
	}
	if err := store.Complete(ctx, job.ID, blob(40)); err != nil {
		t.Fatalf("Complete() = %v", err)
	}

	return job
}

func imageCount(t *testing.T, ctx context.Context, pool *pgxpool.Pool, id string) int {
	t.Helper()

	var n int
	if err := pool.QueryRow(ctx, "SELECT count(*) FROM core.document_images WHERE extraction_id = $1", id).Scan(&n); err != nil {
		t.Fatal(err)
	}

	return n
}

func TestOwnerIsolation(t *testing.T) {
	ctx, _, store := testPools(t)
	a, b := owner(t, "subject-a"), owner(t, "subject-b")
	id := create(t, ctx, store, a, profile.DocumentNIC)

	if _, err := store.GetExtraction(ctx, b, id); !errors.Is(err, profile.ErrNotFound) {
		t.Errorf("GetExtraction() = %v", err)
	}
	if _, err := store.GetImage(ctx, b, id, "front"); !errors.Is(err, profile.ErrNotFound) {
		t.Errorf("GetImage() = %v", err)
	}
	if err := store.Discard(ctx, b, id); !errors.Is(err, profile.ErrNotFound) {
		t.Errorf("Discard() = %v", err)
	}
	if _, err := store.Confirm(ctx, b, id, 0, blob(40)); !errors.Is(err, profile.ErrNotFound) {
		t.Errorf("Confirm() = %v", err)
	}
	if items, err := store.ListExtractions(ctx, b, 20); err != nil || len(items) != 0 {
		t.Errorf("ListExtractions() = %d, %v", len(items), err)
	}
	if items, _ := store.ListExtractions(ctx, a, 20); len(items) != 1 {
		t.Errorf("owner list = %d, want 1", len(items))
	}
}

func TestOneOpenPerType(t *testing.T) {
	ctx, _, store := testPools(t)
	a := owner(t, "subject-a")
	create(t, ctx, store, a, profile.DocumentNIC)

	err := store.CreateExtraction(ctx, profile.NewExtraction{
		ID: newID(t), DocumentType: profile.DocumentNIC, ConsentVersion: "extraction-consent-v1", Owner: a,
		ExpiresAt: time.Now().Add(time.Hour), Images: []profile.SealedImage{{Side: "front", Sealed: blob(40)}},
	})
	if !errors.Is(err, profile.ErrExtractionOpen) {
		t.Errorf("second NIC = %v, want ErrExtractionOpen", err)
	}

	create(t, ctx, store, a, profile.DocumentBirthCertificate)
}

func createStored(t *testing.T, ctx context.Context, store *Store, o citizen.Owner, documentType string) (string, error) {
	t.Helper()

	id := newID(t)
	err := store.CreateExtraction(ctx, profile.NewExtraction{
		ID: id, DocumentType: documentType, ConsentVersion: "extraction-consent-v1", Owner: o,
		Status: profile.StatusStored, ExpiresAt: time.Now().Add(time.Hour),
		Images: []profile.SealedImage{{Side: "front", Sealed: blob(40)}},
	})

	return id, err
}

func TestStoredDocumentWaitsForExecute(t *testing.T) {
	ctx, _, store := testPools(t)
	a := owner(t, "subject-a")
	id, err := createStored(t, ctx, store, a, profile.DocumentNIC)
	if err != nil {
		t.Fatalf("CreateExtraction() = %v", err)
	}

	if _, ok, err := store.ClaimNext(ctx); err != nil || ok {
		t.Fatalf("ClaimNext() on a stored document = %v, %v", ok, err)
	}
	if _, err := store.GetImage(ctx, a, id, "front"); err != nil {
		t.Errorf("GetImage() while stored = %v", err)
	}
	if _, err := createStored(t, ctx, store, a, profile.DocumentNIC); !errors.Is(err, profile.ErrExtractionOpen) {
		t.Errorf("second stored NIC = %v, want ErrExtractionOpen", err)
	}
	if err := store.Execute(ctx, owner(t, "subject-b"), id, time.Now().Add(time.Hour)); !errors.Is(err, profile.ErrNotFound) {
		t.Errorf("Execute() by another owner = %v, want ErrNotFound", err)
	}

	if err := store.Execute(ctx, a, id, time.Now().Add(time.Hour)); err != nil {
		t.Fatalf("Execute() = %v", err)
	}
	if err := store.Execute(ctx, a, id, time.Now().Add(time.Hour)); !errors.Is(err, profile.ErrNotReady) {
		t.Errorf("Execute() on pending = %v, want ErrNotReady", err)
	}
	if job, ok, err := store.ClaimNext(ctx); err != nil || !ok || job.ID != id {
		t.Errorf("ClaimNext() after Execute = %+v, %v, %v", job, ok, err)
	}
	if err := store.Execute(ctx, a, newID(t), time.Now().Add(time.Hour)); !errors.Is(err, profile.ErrNotFound) {
		t.Errorf("Execute() on an unknown id = %v, want ErrNotFound", err)
	}
}

func TestExecuteStartsANewExpiry(t *testing.T) {
	ctx, pool, store := testPools(t)
	a := owner(t, "subject-a")
	id, err := createStored(t, ctx, store, a, profile.DocumentNIC)
	if err != nil {
		t.Fatal(err)
	}

	before, _ := store.GetExtraction(ctx, a, id)
	if err := store.Execute(ctx, a, id, before.ExpiresAt.Add(24*time.Hour)); err != nil {
		t.Fatalf("Execute() = %v", err)
	}

	after, _ := store.GetExtraction(ctx, a, id)
	if !after.ExpiresAt.After(before.ExpiresAt) {
		t.Errorf("expires_at %v is not later than %v", after.ExpiresAt, before.ExpiresAt)
	}
	if _, err := pool.Exec(ctx, "UPDATE core.document_extractions SET expires_at = expires_at + interval '1 hour' WHERE id = $1", id); err == nil {
		t.Error("moving expires_at on a pending row must be refused")
	}
}

func TestStoredDocumentCanBeDiscarded(t *testing.T) {
	ctx, pool, store := testPools(t)
	a := owner(t, "subject-a")
	id, err := createStored(t, ctx, store, a, profile.DocumentNIC)
	if err != nil {
		t.Fatal(err)
	}

	if err := store.Discard(ctx, a, id); err != nil || imageCount(t, ctx, pool, id) != 0 {
		t.Errorf("Discard() = %v, images = %d", err, imageCount(t, ctx, pool, id))
	}
}

func TestExpireOpenHandlesStoredDocuments(t *testing.T) {
	ctx, pool, store := testPools(t)
	a := owner(t, "subject-a")
	id, err := createStored(t, ctx, store, a, profile.DocumentNIC)
	if err != nil {
		t.Fatal(err)
	}

	if n, err := store.ExpireOpen(ctx, time.Now()); err != nil || n != 0 || imageCount(t, ctx, pool, id) != 1 {
		t.Fatalf("ExpireOpen() before expiry = %d, %v, images = %d", n, err, imageCount(t, ctx, pool, id))
	}

	if n, err := store.ExpireOpen(ctx, time.Now().Add(2*time.Hour)); err != nil || n != 1 || imageCount(t, ctx, pool, id) != 0 {
		t.Errorf("ExpireOpen() after expiry = %d, %v, images = %d", n, err, imageCount(t, ctx, pool, id))
	}
}

func TestClaimSkipsLocked(t *testing.T) {
	ctx, _, store := testPools(t)
	create(t, ctx, store, owner(t, "subject-a"), profile.DocumentNIC)
	create(t, ctx, store, owner(t, "subject-b"), profile.DocumentNIC)

	var wg sync.WaitGroup
	jobs := make([]profile.Job, 2)
	found := make([]bool, 2)
	for i := range jobs {
		wg.Add(1)
		go func() {
			defer wg.Done()
			jobs[i], found[i], _ = store.ClaimNext(ctx)
		}()
	}
	wg.Wait()

	if !found[0] || !found[1] || jobs[0].ID == jobs[1].ID {
		t.Errorf("two claims must return different jobs: %v %v", found, jobs)
	}
}

func TestRetryAndFail(t *testing.T) {
	ctx, pool, store := testPools(t)
	id := create(t, ctx, store, owner(t, "subject-a"), profile.DocumentNIC)

	job, ok, err := store.ClaimNext(ctx)
	if err != nil || !ok || job.ID != id || job.Attempts != 1 {
		t.Fatalf("ClaimNext() = %+v, %v, %v", job, ok, err)
	}
	if err := store.Retry(ctx, id, time.Now().Add(-time.Second)); err != nil {
		t.Fatal(err)
	}

	job, ok, _ = store.ClaimNext(ctx)
	if !ok || job.Attempts != 2 {
		t.Fatalf("second claim = %+v, %v", job, ok)
	}
	if err := store.Fail(ctx, id, "ocr_rejected"); err != nil {
		t.Fatal(err)
	}

	if n := imageCount(t, ctx, pool, id); n != 0 {
		t.Errorf("images after Fail = %d", n)
	}
	if e, _ := store.GetExtraction(ctx, owner(t, "subject-a"), id); e.Status != profile.StatusFailed || e.FailureCode != "ocr_rejected" {
		t.Errorf("extraction = %+v", e)
	}
}

func TestReclaimStale(t *testing.T) {
	ctx, pool, store := testPools(t)
	id := create(t, ctx, store, owner(t, "subject-a"), profile.DocumentNIC)
	if _, ok, _ := store.ClaimNext(ctx); !ok {
		t.Fatal("no claim")
	}

	// Within the attempt limit the job goes back to pending
	n, err := store.ReclaimStale(ctx, time.Now().Add(time.Minute), 3)
	if err != nil || n != 1 {
		t.Fatalf("ReclaimStale() = %d, %v", n, err)
	}
	if e, _ := store.GetExtraction(ctx, owner(t, "subject-a"), id); e.Status != profile.StatusPending {
		t.Errorf("status = %s", e.Status)
	}

	// The row reclaimed to pending keeps its images
	if n := imageCount(t, ctx, pool, id); n != 2 {
		t.Errorf("images after reclaim to pending = %d, want 2", n)
	}

	// At the limit it fails and loses its images
	if _, ok, _ := store.ClaimNext(ctx); !ok {
		t.Fatal("no second claim")
	}
	if n, _ := store.ReclaimStale(ctx, time.Now().Add(time.Minute), 2); n != 1 {
		t.Errorf("second reclaim = %d", n)
	}
	if n := imageCount(t, ctx, pool, id); n != 0 {
		t.Errorf("images after failed reclaim = %d, want 0", n)
	}
	if e, _ := store.GetExtraction(ctx, owner(t, "subject-a"), id); e.Status != profile.StatusFailed || e.FailureCode != "processing_timeout" {
		t.Errorf("extraction = %+v", e)
	}
}

func TestExpireOpen(t *testing.T) {
	ctx, pool, store := testPools(t)
	a := owner(t, "subject-a")
	id := create(t, ctx, store, a, profile.DocumentNIC)
	complete(t, ctx, store)

	n, err := store.ExpireOpen(ctx, time.Now().Add(2*time.Hour))
	if err != nil || n != 1 {
		t.Fatalf("ExpireOpen() = %d, %v", n, err)
	}

	e, _ := store.GetExtraction(ctx, a, id)
	if e.Status != profile.StatusDiscarded || e.SealedResult != nil || imageCount(t, ctx, pool, id) != 0 {
		t.Errorf("extraction after expiry = %+v", e)
	}
}

func TestConfirmRevision(t *testing.T) {
	ctx, pool, store := testPools(t)
	a := owner(t, "subject-a")
	id := create(t, ctx, store, a, profile.DocumentNIC)
	complete(t, ctx, store)

	if revision, err := store.Confirm(ctx, a, id, 0, blob(40)); err != nil || revision != 1 {
		t.Fatalf("Confirm() = %d, %v", revision, err)
	}

	e, _ := store.GetExtraction(ctx, a, id)
	if e.Status != profile.StatusConfirmed || e.SealedResult != nil || imageCount(t, ctx, pool, id) != 0 {
		t.Errorf("extraction after confirm = %+v", e)
	}

	// A second extraction confirmed against a stale revision is refused, and stays completed
	second := create(t, ctx, store, a, profile.DocumentBirthCertificate)
	complete(t, ctx, store)
	if _, err := store.Confirm(ctx, a, second, 0, blob(40)); !errors.Is(err, profile.ErrProfileChanged) {
		t.Errorf("stale revision = %v, want ErrProfileChanged", err)
	}
	if revision, err := store.Confirm(ctx, a, second, 1, blob(40)); err != nil || revision != 2 {
		t.Errorf("Confirm(1) = %d, %v", revision, err)
	}
}

func TestStatusTriggerRefusesBadChange(t *testing.T) {
	ctx, pool, store := testPools(t)
	a := owner(t, "subject-a")
	id := create(t, ctx, store, a, profile.DocumentNIC)
	complete(t, ctx, store)
	if _, err := store.Confirm(ctx, a, id, 0, blob(40)); err != nil {
		t.Fatal(err)
	}

	if _, err := pool.Exec(ctx, "UPDATE core.document_extractions SET status = 'pending' WHERE id = $1", id); err == nil {
		t.Error("confirmed -> pending must be refused")
	}
}

func TestRuntimeRoleCannotDelete(t *testing.T) {
	ctx, pool, _ := testPools(t)

	if _, err := pool.Exec(ctx, "DELETE FROM core.citizen_personal_details"); err == nil {
		t.Error("the runtime role must not delete personal details")
	}
}

func TestFailAfterReclaimKeepsImages(t *testing.T) {
	ctx, pool, store := testPools(t)
	a := owner(t, "subject-a")
	id := create(t, ctx, store, a, profile.DocumentNIC)

	// A stale worker fails a job that was reclaimed to pending
	if _, ok, _ := store.ClaimNext(ctx); !ok {
		t.Fatal("no claim")
	}
	if n, err := store.ReclaimStale(ctx, time.Now().Add(time.Hour), 3); err != nil || n != 1 {
		t.Fatalf("ReclaimStale() = %d, %v", n, err)
	}
	if err := store.Fail(ctx, id, "agent_unavailable"); !errors.Is(err, profile.ErrNotReady) {
		t.Errorf("Fail() after reclaim = %v, want ErrNotReady", err)
	}
	if e, _ := store.GetExtraction(ctx, a, id); imageCount(t, ctx, pool, id) != 2 || e.Status != profile.StatusPending {
		t.Errorf("after reclaim: status = %s, images = %d", e.Status, imageCount(t, ctx, pool, id))
	}

	// A stale worker fails a job another worker completed
	complete(t, ctx, store)
	if err := store.Fail(ctx, id, "agent_unavailable"); !errors.Is(err, profile.ErrNotReady) {
		t.Errorf("Fail() after complete = %v, want ErrNotReady", err)
	}
	if e, _ := store.GetExtraction(ctx, a, id); imageCount(t, ctx, pool, id) != 2 || e.Status != profile.StatusCompleted {
		t.Errorf("after complete: status = %s, images = %d", e.Status, imageCount(t, ctx, pool, id))
	}
}
