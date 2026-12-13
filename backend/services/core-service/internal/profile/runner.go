package profile

import (
	"context"
	"errors"
	"log/slog"
	"sync"
	"time"
)

const (
	maintenanceEvery = time.Minute
	storeTimeout     = 10 * time.Second
	imageUnreadable  = "image_unreadable"
	invalidResult    = "invalid_agent_result"
	agentUnavailable = "agent_unavailable"
)

// backoff is the wait before attempt n+1, by attempts made so far; the last value is reused.
var backoff = []time.Duration{30 * time.Second, 2 * time.Minute, 10 * time.Minute}

// Runner claims pending extractions, asks the agent and stores the sealed result.
type Runner struct {
	cfg       Config
	jobs      JobStore
	extractor Extractor
	sealer    Sealer
	now       Clock
	logger    *slog.Logger
}

// NewRunner builds the runner; every dependency is required.
func NewRunner(cfg Config, jobs JobStore, extractor Extractor, sealer Sealer, now Clock, logger *slog.Logger) (*Runner, error) {
	if jobs == nil || extractor == nil || sealer == nil || now == nil {
		return nil, errors.New("invalid extraction runner dependencies")
	}

	if logger == nil {
		logger = slog.Default()
	}

	return &Runner{cfg: cfg, jobs: jobs, extractor: extractor, sealer: sealer, now: now, logger: logger}, nil
}

// Run blocks until ctx is done and every worker has returned.
func (r *Runner) Run(ctx context.Context) {
	var group sync.WaitGroup

	for i := 0; i < r.cfg.Workers; i++ {
		group.Add(1)
		go func() {
			defer group.Done()
			for ctx.Err() == nil {
				if r.RunOnce(ctx) {
					continue
				}

				if !wait(ctx, r.cfg.PollInterval) {
					return
				}
			}
		}()
	}

	group.Add(1)
	go func() {
		defer group.Done()
		for wait(ctx, maintenanceEvery) {
			r.Maintain(ctx)
		}
	}()

	group.Wait()
}

// RunOnce processes at most one job; it returns true when one was claimed.
func (r *Runner) RunOnce(ctx context.Context) bool {
	job, found, err := r.jobs.ClaimNext(ctx)
	if err != nil {
		r.logger.Error("extraction job claim failed", "outcome", "claim_failed")
		return false
	}
	if !found {
		return false
	}

	started := time.Now()
	outcome := r.process(ctx, job)

	// These outcomes fail every job until an operator acts, so they log at error level
	level := slog.LevelInfo
	switch outcome {
	case "agent_auth", "agent_error", "extraction_disabled":
		level = slog.LevelError
	}

	r.logger.Log(ctx, level, "extraction job finished",
		"job_id", job.ID,
		"document_type", job.DocumentType,
		"outcome", outcome,
		"attempts", job.Attempts,
		"duration_ms", time.Since(started).Milliseconds(),
	)

	return true
}

// Maintain frees stale jobs and expires open extractions past their retention.
func (r *Runner) Maintain(ctx context.Context) {
	now := r.now()

	reclaimed, err := r.jobs.ReclaimStale(ctx, now.Add(-(r.cfg.AgentTimeout + time.Minute)), r.cfg.MaxAttempts)
	if err != nil {
		r.logger.Error("extraction maintenance failed", "outcome", "store_failed")
	} else if reclaimed > 0 {
		r.logger.Info("extraction jobs reclaimed", "count", reclaimed)
	}

	expired, err := r.jobs.ExpireOpen(ctx, now)
	if err != nil {
		r.logger.Error("extraction maintenance failed", "outcome", "store_failed")
	} else if expired > 0 {
		r.logger.Info("extractions expired", "count", expired)
	}
}

// process runs one claimed job and returns its outcome code; store errors leave the job for ReclaimStale.
func (r *Runner) process(ctx context.Context, job Job) string {
	images, err := r.openImages(ctx, job)
	if err != nil {
		return r.fail(ctx, job, imageUnreadable)
	}

	callCtx, cancel := context.WithTimeout(ctx, r.cfg.AgentTimeout)
	defer cancel()

	raw, err := r.extractor.Extract(callCtx, job.ID, job.DocumentType, images)

	// A shutdown frees the job at once for the next pod; the attempt count stays as it is
	if ctx.Err() != nil {
		return r.retryAt(ctx, job, r.now())
	}
	if err != nil {
		return r.handleError(ctx, job, err)
	}

	canonical, err := DecodeResult(raw, job.DocumentType)
	if err != nil {
		return r.fail(ctx, job, invalidResult)
	}

	sealed, err := r.sealer.Seal(canonical, resultAAD(job.Owner, job.ID))
	if err != nil {
		return r.fail(ctx, job, invalidResult)
	}

	storeCtx, cancelStore := storeContext(ctx)
	defer cancelStore()
	if err := r.jobs.Complete(storeCtx, job.ID, sealed); err != nil {
		return "store_failed"
	}

	return "completed"
}

func (r *Runner) openImages(ctx context.Context, job Job) ([]Image, error) {
	storeCtx, cancel := storeContext(ctx)
	defer cancel()

	sealedImages, err := r.jobs.LoadImages(storeCtx, job.ID)
	if err != nil || len(sealedImages) == 0 {
		return nil, ErrUnavailable
	}

	images := make([]Image, 0, len(sealedImages))
	for _, sealed := range sealedImages {
		plain, err := r.sealer.Open(sealed.Sealed, imageAAD(job.Owner, job.ID, sealed.Side))
		if err != nil {
			return nil, ErrUnavailable
		}

		images = append(images, Image{Side: sealed.Side, JPEG: plain})
	}

	return images, nil
}

// handleError retries a retryable failure while attempts remain, otherwise fails the job with the code.
func (r *Runner) handleError(ctx context.Context, job Job, err error) string {
	var failure *ExtractorError
	if !errors.As(err, &failure) {
		failure = &ExtractorError{Code: agentUnavailable, Retryable: true}
	}

	if !failure.Retryable {
		return r.fail(ctx, job, failure.Code)
	}

	if job.Attempts >= r.cfg.MaxAttempts {
		return r.fail(ctx, job, agentUnavailable)
	}

	index := min(max(job.Attempts-1, 0), len(backoff)-1)

	return r.retryAt(ctx, job, r.now().Add(backoff[index]))
}

func (r *Runner) retryAt(ctx context.Context, job Job, next time.Time) string {
	storeCtx, cancel := storeContext(ctx)
	defer cancel()

	if err := r.jobs.Retry(storeCtx, job.ID, next); err != nil {
		return "store_failed"
	}

	return "retry"
}

func (r *Runner) fail(ctx context.Context, job Job, code string) string {
	storeCtx, cancel := storeContext(ctx)
	defer cancel()

	if err := r.jobs.Fail(storeCtx, job.ID, code); err != nil {
		return "store_failed"
	}

	return code
}

// storeContext keeps a store write alive through shutdown, bounded so a job is never held past its stale cut-off.
func storeContext(ctx context.Context) (context.Context, context.CancelFunc) {
	return context.WithTimeout(context.WithoutCancel(ctx), storeTimeout)
}

// wait sleeps for d and returns false when ctx ended first.
func wait(ctx context.Context, d time.Duration) bool {
	timer := time.NewTimer(d)
	defer timer.Stop()

	select {
	case <-ctx.Done():
		return false
	case <-timer.C:
		return true
	}
}
