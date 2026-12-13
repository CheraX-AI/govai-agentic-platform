package profile

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

type fakeJobs struct {
	mu        sync.Mutex
	job       *Job
	images    []SealedImage
	completed [][]byte
	retries   []time.Time
	failures  []string
	reclaimed time.Time
	maxAtt    int
	expired   time.Time
}

func (f *fakeJobs) ClaimNext(context.Context) (Job, bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()

	if f.job == nil {
		return Job{}, false, nil
	}

	job := *f.job
	f.job = nil

	return job, true, nil
}

func (f *fakeJobs) LoadImages(context.Context, string) ([]SealedImage, error) { return f.images, nil }

func (f *fakeJobs) Complete(_ context.Context, _ string, sealed []byte) error {
	f.completed = append(f.completed, sealed)
	return nil
}

func (f *fakeJobs) Retry(_ context.Context, _ string, next time.Time) error {
	f.retries = append(f.retries, next)
	return nil
}

func (f *fakeJobs) Fail(_ context.Context, _ string, code string) error {
	f.failures = append(f.failures, code)
	return nil
}

func (f *fakeJobs) ReclaimStale(_ context.Context, before time.Time, maxAttempts int) (int, error) {
	f.reclaimed, f.maxAtt = before, maxAttempts
	return 1, nil
}

func (f *fakeJobs) ExpireOpen(_ context.Context, now time.Time) (int, error) {
	f.expired = now
	return 0, nil
}

type fakeExtractor struct {
	result []byte
	err    error
	calls  int
	images []Image
}

func (f *fakeExtractor) Extract(_ context.Context, _, _ string, images []Image) ([]byte, error) {
	f.calls++
	f.images = images

	return f.result, f.err
}

type runnerSetup struct {
	runner    *Runner
	jobs      *fakeJobs
	extractor *fakeExtractor
	sealer    *fakeSealer
	logs      *bytes.Buffer
}

func newRunnerSetup(t *testing.T, attempts int) *runnerSetup {
	t.Helper()

	owner, _ := citizen.NewOwner("https://issuer.test", "citizen-a")
	jobs := &fakeJobs{
		job:    &Job{ID: "0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f", DocumentType: DocumentNIC, Owner: owner, Attempts: attempts},
		images: []SealedImage{{Side: "front", Sealed: []byte("sealed:IMAGE-BYTES-SYNTHETIC")}},
	}
	extractor := &fakeExtractor{result: encodeJSON(resultMap(DocumentNIC))}
	sealer := &fakeSealer{}
	logs := &bytes.Buffer{}

	cfg := Config{Workers: 1, PollInterval: 10 * time.Millisecond, MaxAttempts: 3, AgentTimeout: 60 * time.Second}
	runner, err := NewRunner(cfg, jobs, extractor, sealer, func() time.Time { return testNow }, slog.New(slog.NewJSONHandler(logs, nil)))
	if err != nil {
		t.Fatal(err)
	}

	return &runnerSetup{runner, jobs, extractor, sealer, logs}
}

func encodeJSON(value any) []byte {
	data, _ := json.Marshal(value)
	return data
}

func TestRunOnceWithoutJob(t *testing.T) {
	setup := newRunnerSetup(t, 1)
	setup.jobs.job = nil

	if setup.runner.RunOnce(context.Background()) || setup.extractor.calls != 0 {
		t.Error("no job must mean no work")
	}
}

func TestRunOnceHappyPath(t *testing.T) {
	setup := newRunnerSetup(t, 1)
	job := *setup.jobs.job

	if !setup.runner.RunOnce(context.Background()) || len(setup.jobs.completed) != 1 {
		t.Fatalf("completed = %d", len(setup.jobs.completed))
	}

	// The result is sealed under the job's own AAD
	last := setup.sealer.aads[len(setup.sealer.aads)-1]
	if !bytes.Equal(last, resultAAD(job.Owner, job.ID)) {
		t.Error("result sealed with a different AAD")
	}
	if !bytes.Equal(setup.sealer.aads[0], imageAAD(job.Owner, job.ID, "front")) {
		t.Error("image opened with a different AAD")
	}
	if string(setup.extractor.images[0].JPEG) != "IMAGE-BYTES-SYNTHETIC" {
		t.Error("the extractor did not get the decrypted image")
	}
}

func TestInvalidResultFails(t *testing.T) {
	setup := newRunnerSetup(t, 1)
	setup.extractor.result = []byte(`{"version":1}`)

	setup.runner.RunOnce(context.Background())

	if len(setup.jobs.failures) != 1 || setup.jobs.failures[0] != "invalid_agent_result" || len(setup.jobs.completed) != 0 {
		t.Errorf("failures = %v", setup.jobs.failures)
	}
}

func TestRetryBackoffAndExhaustion(t *testing.T) {
	retryable := &ExtractorError{Code: "agent_unavailable", Retryable: true}

	for attempts, wait := range map[int]time.Duration{1: 30 * time.Second, 2: 2 * time.Minute} {
		setup := newRunnerSetup(t, attempts)
		setup.extractor.err = retryable
		setup.runner.RunOnce(context.Background())

		if len(setup.jobs.retries) != 1 || !setup.jobs.retries[0].Equal(testNow.Add(wait)) {
			t.Errorf("attempt %d: retries = %v", attempts, setup.jobs.retries)
		}
	}

	setup := newRunnerSetup(t, 3)
	setup.extractor.err = retryable
	setup.runner.RunOnce(context.Background())

	if len(setup.jobs.retries) != 0 || len(setup.jobs.failures) != 1 || setup.jobs.failures[0] != "agent_unavailable" {
		t.Errorf("exhausted: retries = %v, failures = %v", setup.jobs.retries, setup.jobs.failures)
	}
}

func TestPlainErrorIsRetried(t *testing.T) {
	setup := newRunnerSetup(t, 1)
	setup.extractor.err = errors.New("network down")

	setup.runner.RunOnce(context.Background())

	if len(setup.jobs.retries) != 1 {
		t.Errorf("retries = %v", setup.jobs.retries)
	}
}

func TestNonRetryableFailsWithItsCode(t *testing.T) {
	setup := newRunnerSetup(t, 1)
	setup.extractor.err = &ExtractorError{Code: "ocr_rejected"}

	setup.runner.RunOnce(context.Background())

	if len(setup.jobs.failures) != 1 || setup.jobs.failures[0] != "ocr_rejected" || len(setup.jobs.retries) != 0 {
		t.Errorf("failures = %v", setup.jobs.failures)
	}
}

func TestUnreadableImageSkipsTheExtractor(t *testing.T) {
	setup := newRunnerSetup(t, 1)
	setup.jobs.images = []SealedImage{{Side: "front", Sealed: []byte("tampered")}}

	setup.runner.RunOnce(context.Background())

	if setup.extractor.calls != 0 || len(setup.jobs.failures) != 1 || setup.jobs.failures[0] != "image_unreadable" {
		t.Errorf("calls = %d, failures = %v", setup.extractor.calls, setup.jobs.failures)
	}
}

func TestRunStopsWhenContextIsCancelled(t *testing.T) {
	setup := newRunnerSetup(t, 1)
	setup.jobs.job = nil
	ctx, cancel := context.WithCancel(context.Background())

	done := make(chan struct{})
	go func() {
		setup.runner.Run(ctx)
		close(done)
	}()

	time.Sleep(50 * time.Millisecond)
	cancel()

	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("Run did not stop")
	}
}

type cancellingExtractor struct{ cancel context.CancelFunc }

func (c cancellingExtractor) Extract(context.Context, string, string, []Image) ([]byte, error) {
	c.cancel()
	return nil, context.Canceled
}

func TestShutdownPutsTheJobBackAtOnce(t *testing.T) {
	setup := newRunnerSetup(t, 1)
	ctx, cancel := context.WithCancel(context.Background())
	setup.runner.extractor = cancellingExtractor{cancel}

	setup.runner.RunOnce(ctx)

	if len(setup.jobs.retries) != 1 || !setup.jobs.retries[0].Equal(testNow) || len(setup.jobs.failures) != 0 {
		t.Errorf("retries = %v, failures = %v", setup.jobs.retries, setup.jobs.failures)
	}
}

func TestConfigurationFailuresLogAtErrorLevel(t *testing.T) {
	setup := newRunnerSetup(t, 1)
	setup.extractor.err = &ExtractorError{Code: "agent_auth"}
	setup.runner.RunOnce(context.Background())

	if !strings.Contains(setup.logs.String(), `"level":"ERROR"`) || !strings.Contains(setup.logs.String(), "agent_auth") {
		t.Errorf("logs = %s", setup.logs)
	}

	setup = newRunnerSetup(t, 1)
	setup.runner.RunOnce(context.Background())
	if strings.Contains(setup.logs.String(), `"level":"ERROR"`) {
		t.Error("a completed job must not log at error level")
	}
}

func TestMaintainCutOff(t *testing.T) {
	setup := newRunnerSetup(t, 1)

	setup.runner.Maintain(context.Background())

	if want := testNow.Add(-2 * time.Minute); !setup.jobs.reclaimed.Equal(want) || setup.jobs.maxAtt != 3 || !setup.jobs.expired.Equal(testNow) {
		t.Errorf("reclaimed = %v, max = %d, expired = %v", setup.jobs.reclaimed, setup.jobs.maxAtt, setup.jobs.expired)
	}
}

func TestLogsHoldNoValues(t *testing.T) {
	// The happy path, then the error path with values inside the error text
	setup := newRunnerSetup(t, 1)
	setup.runner.RunOnce(context.Background())

	setup.jobs.job = &Job{ID: "1b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f", DocumentType: DocumentNIC, Attempts: 1}
	setup.extractor.err = errors.New("Test Citizen Sample 199013700000")
	setup.runner.RunOnce(context.Background())

	if len(setup.jobs.retries) != 1 {
		t.Fatalf("the error path did not run: retries = %d", len(setup.jobs.retries))
	}

	logs := setup.logs.String()
	for _, secret := range []string{"Test Citizen Sample", "199013700000", "IMAGE-BYTES-SYNTHETIC", "citizen-a"} {
		if strings.Contains(logs, secret) {
			t.Errorf("logs hold %q", secret)
		}
	}
	if !strings.Contains(logs, "extraction job finished") {
		t.Error("no completion log")
	}
}
