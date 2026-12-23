// Wallet routes: browser document requests forwarded to core with the session's token.
package handler

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"
	"regexp"
	"time"
	"unicode/utf8"

	"github.com/gin-gonic/gin"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/chatgateway"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/websession"
)

const (
	maxDocumentRequestBytes = 16 << 10
	maxDecisions            = 20
	maxDecisionValueRunes   = 300
	uploadReadWindow        = 25 * time.Second
	uploadBudget            = 35 * time.Second
)

var (
	// plainRevision is a JSON integer without sign, fraction, exponent or leading zero.
	plainRevision = regexp.MustCompile(`^(0|[1-9][0-9]{0,15})$`)
	decisionName  = regexp.MustCompile(`^[a-z][a-z0-9_]{0,63}$`)
)

// DocumentForwarder is the part of the core client the wallet routes use.
type DocumentForwarder interface {
	Documents(context.Context, string, chatgateway.DocumentRequest) (chatgateway.DocumentReply, error)
	UploadDocument(context.Context, string, string, io.Reader, int64) (chatgateway.DocumentReply, error)
}

type webDocuments struct {
	upstream DocumentForwarder
	access   accessForwarder
	uploads  chan struct{}
}

// EnableDocuments must run before serving; it shares the chat gateway's fixed core host.
func (h *WebSessionHandler) EnableDocuments(upstream DocumentForwarder) error {
	access, ok := h.service.(accessForwarder)
	if !ok || upstream == nil {
		return chatgateway.ErrUnavailable
	}

	h.documents = &webDocuments{upstream, access, make(chan struct{}, 2)}
	return nil
}

// Documents lists, reads, executes, confirms or discards the session owner's wallet documents; POST and CSRF even for reads.
func (h *WebSessionHandler) Documents(c *gin.Context) {
	if h.documents == nil {
		c.Status(404)
		return
	}

	ctx, done, ok := h.begin(c, true)
	if !ok {
		return
	}

	defer done()
	raw, csrf, ok := h.documentSession(c)
	if !ok {
		return
	}

	media, params, err := mime.ParseMediaType(c.GetHeader("Content-Type"))
	if err != nil || media != "application/json" || len(params) > 1 ||
		(params["charset"] != "" && params["charset"] != "utf-8" && params["charset"] != "UTF-8") ||
		len(c.Request.Header.Values("Content-Type")) != 1 ||
		c.GetHeader("Content-Encoding") != "" || c.Request.URL.RawQuery != "" {
		errorResponse(c, 415, "unsupported_media_type", "Use UTF-8 JSON.")
		return
	}

	q, err := parseDocumentRequest(c.Request.Body)
	if err != nil {
		errorResponse(c, 400, "invalid_document_request", "The document request is invalid.")
		return
	}

	// The owner comes from the session's token in core, never from this body
	ctx = chatgateway.WithRequestID(ctx, c.Writer.Header().Get("X-Request-ID"))
	var reply chatgateway.DocumentReply
	err = h.documents.access.WithAccess(ctx, raw, csrf, func(ctx context.Context, access string) error {
		var e error
		reply, e = h.documents.upstream.Documents(ctx, access, q)
		return e
	})
	if err == nil && ctx.Err() != nil {
		err = chatgateway.ErrTimeout
	}

	if err != nil {
		documentFailed(c, err)
		return
	}

	writeDocumentReply(c, q.Action, reply)
}

// UploadDocument streams a checked multipart upload to core; the body is never held in memory here.
func (h *WebSessionHandler) UploadDocument(c *gin.Context) {
	if h.documents == nil {
		c.Status(404)
		return
	}

	ctx, done, ok := h.begin(c, true)
	if !ok {
		return
	}

	defer done()
	raw, csrf, ok := h.documentSession(c)
	if !ok {
		return
	}

	media, params, err := mime.ParseMediaType(c.GetHeader("Content-Type"))
	if err != nil || media != "multipart/form-data" || len(params) != 1 || params["boundary"] == "" ||
		len(c.Request.Header.Values("Content-Type")) != 1 ||
		c.GetHeader("Content-Encoding") != "" || c.Request.URL.RawQuery != "" {
		errorResponse(c, 415, "unsupported_media_type", "Use multipart/form-data.")
		return
	}

	switch {
	case c.Request.ContentLength <= 0:
		errorResponse(c, 411, "length_required", "A Content-Length is required.")
		return
	case c.Request.ContentLength > chatgateway.MaxDocumentUpload:
		errorResponse(c, 413, "request_too_large", "The upload is too large.")
		return
	}

	select {
	case h.documents.uploads <- struct{}{}:
		defer func() { <-h.documents.uploads }()
	default:
		c.Header("Retry-After", "2")
		errorResponse(c, 503, "documents_busy", "Uploads are busy. Try again shortly.")
		return
	}

	controller := http.NewResponseController(c.Writer)
	if err := controller.SetReadDeadline(time.Now().Add(uploadReadWindow)); err != nil && !errors.Is(err, http.ErrNotSupported) {
		errorResponse(c, 503, "documents_unavailable", "Documents are temporarily unavailable.")
		return
	}

	defer func() { _ = controller.SetReadDeadline(time.Time{}) }()
	ctx = chatgateway.WithRequestID(ctx, c.Writer.Header().Get("X-Request-ID"))
	body := &recordedBody{reader: c.Request.Body}
	var reply chatgateway.DocumentReply
	err = h.documents.access.WithAccess(ctx, raw, csrf, func(ctx context.Context, access string) error {
		var e error
		reply, e = h.documents.upstream.UploadDocument(ctx, access, c.GetHeader("Content-Type"), body, c.Request.ContentLength)
		return e
	})
	if err == nil && ctx.Err() != nil {
		err = chatgateway.ErrTimeout
	}

	var tooBig *http.MaxBytesError
	if err != nil && errors.As(body.err, &tooBig) {
		errorResponse(c, 413, "request_too_large", "The upload is too large.")
		return
	}

	if err != nil {
		documentFailed(c, err)
		return
	}

	writeDocumentReply(c, "upload", reply)
}

// recordedBody remembers why reading the browser's body failed, because the HTTP client hides it.
type recordedBody struct {
	reader io.Reader
	err    error
}

func (b *recordedBody) Read(p []byte) (int, error) {
	n, err := b.reader.Read(p)
	if err != nil && err != io.EOF && b.err == nil {
		b.err = err
	}

	return n, err
}

// documentSession reads the session cookie and the single CSRF token; it answers 401 or 403 when they are missing.
func (h *WebSessionHandler) documentSession(c *gin.Context) (string, string, bool) {
	raw, ok := webCookie(c)
	if !ok {
		webFail(c, 401, "session_rejected")
		return "", "", false
	}

	tokens := c.Request.Header.Values("X-CSRF-Token")
	if len(tokens) != 1 || !validWebSecret(tokens[0]) {
		webFail(c, 403, "csrf_required")
		return "", "", false
	}

	return raw, tokens[0], true
}

// documentFailed maps a gateway error to the browser's status and code.
func documentFailed(c *gin.Context, err error) {
	switch {
	case errors.Is(err, websession.ErrDenied), errors.Is(err, chatgateway.ErrDenied):
		webFail(c, 401, "session_rejected")
	case errors.Is(err, chatgateway.ErrDocumentsOff):
		errorResponse(c, 404, "documents_unavailable", "Documents are not available.")
	case errors.Is(err, chatgateway.ErrTimeout), errors.Is(err, context.DeadlineExceeded):
		errorResponse(c, 504, "documents_timeout", "The document request timed out.")
	case errors.Is(err, chatgateway.ErrResponse):
		errorResponse(c, 502, "invalid_documents_response", "Unable to read the document answer.")
	default:
		errorResponse(c, 503, "documents_unavailable", "Documents are temporarily unavailable.")
	}
}

// writeDocumentReply sends core's success body, or its allow-listed error, with the browser-safe headers.
func writeDocumentReply(c *gin.Context, action string, reply chatgateway.DocumentReply) {
	const jsonMedia = "application/json; charset=utf-8"
	switch {
	case reply.Status >= 400:
		if reply.RetryAfter != "" {
			c.Header("Retry-After", reply.RetryAfter)
		}

		c.Data(reply.Status, jsonMedia, reply.Body.Bytes())
	case action == chatgateway.DocumentDiscard:
		c.Status(204)
	case action == chatgateway.DocumentImage:
		c.Header("Content-Disposition", "inline")
		c.Data(200, "image/jpeg", reply.Body.Bytes())
	default:
		c.Data(reply.Status, jsonMedia, reply.Body.Bytes())
	}
}

type documentDecision struct {
	Action string  `json:"action"`
	Value  *string `json:"value,omitempty"`
}

type documentConfirm struct {
	ProfileRevision int64                       `json:"profile_revision"`
	Decisions       map[string]documentDecision `json:"decisions"`
}

// parseDocumentRequest reads one object with exact-case fields, each once, allowed for its action.
func parseDocumentRequest(reader io.Reader) (chatgateway.DocumentRequest, error) {
	invalid := chatgateway.DocumentRequest{}
	body, err := io.ReadAll(io.LimitReader(reader, maxDocumentRequestBytes+1))
	if err != nil || len(body) > maxDocumentRequestBytes || !utf8.Valid(body) || !json.Valid(body) {
		return invalid, websession.ErrUnavailable
	}

	fields, err := historyFields(body)
	if err != nil {
		return invalid, err
	}

	var q chatgateway.DocumentRequest
	if json.Unmarshal(fields["action"], &q.Action) != nil {
		return invalid, websession.ErrUnavailable
	}

	allowed := map[string]bool{"action": true}
	switch q.Action {
	case chatgateway.DocumentList, chatgateway.DocumentDrafts:
	case chatgateway.DocumentGet, chatgateway.DocumentExecute, chatgateway.DocumentDiscard:
		allowed["extraction_id"] = true
	case chatgateway.DocumentImage:
		allowed["extraction_id"], allowed["side"] = true, true
	case chatgateway.DocumentConfirm:
		allowed["extraction_id"], allowed["profile_revision"], allowed["decisions"] = true, true, true
	case chatgateway.DocumentDraft:
		allowed["draft_id"] = true
	default:
		return invalid, websession.ErrUnavailable
	}

	for name := range fields {
		if !allowed[name] {
			return invalid, websession.ErrUnavailable
		}
	}

	if allowed["extraction_id"] {
		raw, present := fields["extraction_id"]
		if !present || json.Unmarshal(raw, &q.ExtractionID) != nil || !chatgateway.ValidDocumentID(q.ExtractionID) {
			return invalid, websession.ErrUnavailable
		}
	}

	if allowed["draft_id"] {
		raw, present := fields["draft_id"]
		if !present || json.Unmarshal(raw, &q.DraftID) != nil || !chatgateway.ValidDocumentID(q.DraftID) {
			return invalid, websession.ErrUnavailable
		}
	}

	if allowed["side"] {
		raw, present := fields["side"]
		if !present || json.Unmarshal(raw, &q.Side) != nil || (q.Side != "front" && q.Side != "back") {
			return invalid, websession.ErrUnavailable
		}
	}

	if q.Action == chatgateway.DocumentConfirm {
		confirm, err := parseConfirm(fields)
		if err != nil {
			return invalid, err
		}

		if q.Body, err = json.Marshal(confirm); err != nil {
			return invalid, websession.ErrUnavailable
		}
	}

	return q, nil
}

// parseConfirm checks the revision and every decision, so only known keys reach core.
func parseConfirm(fields map[string]json.RawMessage) (documentConfirm, error) {
	invalid := documentConfirm{}
	var confirm documentConfirm
	revision, present := fields["profile_revision"]
	if !present || !plainRevision.Match(revision) || json.Unmarshal(revision, &confirm.ProfileRevision) != nil {
		return invalid, websession.ErrUnavailable
	}

	decisions, err := historyFields(fields["decisions"])
	if err != nil || len(decisions) > maxDecisions {
		return invalid, websession.ErrUnavailable
	}

	confirm.Decisions = make(map[string]documentDecision, len(decisions))
	for name, raw := range decisions {
		if !decisionName.MatchString(name) {
			return invalid, websession.ErrUnavailable
		}

		decision, err := parseDecision(raw)
		if err != nil {
			return invalid, err
		}

		confirm.Decisions[name] = decision
	}

	return confirm, nil
}

// parseDecision reads one decision object; a value is kept only for an edit.
func parseDecision(raw json.RawMessage) (documentDecision, error) {
	invalid := documentDecision{}
	fields, err := historyFields(raw)
	if err != nil {
		return invalid, err
	}

	for name := range fields {
		if name != "action" && name != "value" {
			return invalid, websession.ErrUnavailable
		}
	}

	var decision documentDecision
	if json.Unmarshal(fields["action"], &decision.Action) != nil ||
		(decision.Action != "accept" && decision.Action != "edit" && decision.Action != "keep") {
		return invalid, websession.ErrUnavailable
	}

	value, present := fields["value"]
	if !present {
		return decision, nil
	}

	var text string
	if json.Unmarshal(value, &text) != nil || utf8.RuneCountInString(text) > maxDecisionValueRunes {
		return invalid, websession.ErrUnavailable
	}

	if decision.Action == "edit" {
		decision.Value = &text
	}

	return decision, nil
}
