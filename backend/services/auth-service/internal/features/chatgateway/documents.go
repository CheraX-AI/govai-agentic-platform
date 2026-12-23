// Documents forwards checked wallet requests to core's document extraction routes.
package chatgateway

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"
	"net/url"
	"regexp"
	"strings"
)

// Document actions the browser may ask for.
const (
	DocumentList    = "list"
	DocumentGet     = "get"
	DocumentImage   = "image"
	DocumentExecute = "execute"
	DocumentDiscard = "discard"
	DocumentConfirm = "confirm"
	// DocumentDraft reads the citizen's own application draft for the chat's draft card.
	DocumentDraft = "draft"
	// DocumentDrafts lists the citizen's own application drafts for the Artifacts page; no values are returned.
	DocumentDrafts = "drafts"
)

const (
	documentsPath    = "/api/v1/documents/extractions"
	draftsPath       = "/api/v1/drafts"
	maxDocumentJSON  = 64 << 10
	maxDocumentImage = 6 << 20
	maxDocumentSmall = 1 << 10

	// MaxDocumentUpload is the largest multipart upload forwarded to core: two images plus the form.
	MaxDocumentUpload = 12<<20 + 64<<10
)

// ErrDocumentsOff means core has no document routes (the feature is off or core is older).
var ErrDocumentsOff = errors.New("chat_gateway_documents_off")

var documentIDPattern = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`)

var retryAfterPattern = regexp.MustCompile(`^[0-9]{1,4}$`)

// passThroughCodes are the core error codes the browser may see unchanged; their bodies never hold values.
var passThroughCodes = map[string]bool{
	"invalid_document": true, "consent_required": true, "not_found": true, "extraction_open": true,
	"extraction_not_ready": true, "extraction_unavailable": true, "image_too_large": true, "upload_busy": true,
	"storage_unavailable": true, "field_invalid": true, "nothing_to_save": true, "profile_changed": true,
	"invalid_request": true, "request_too_large": true, "draft_not_found": true,
}

var passThroughStatuses = map[int]bool{400: true, 404: true, 409: true, 413: true, 422: true, 503: true}

// ValidDocumentID reports whether id is a lowercase UUID v4 in text form.
func ValidDocumentID(id string) bool { return documentIDPattern.MatchString(id) }

// DocumentRequest is a checked browser wallet request; Body is the re-encoded confirm JSON only.
type DocumentRequest struct {
	Action, ExtractionID, Side, DraftID string
	Body                                []byte
}

// DocumentReply is core's answer: a success, or an allow-listed core error passed on with its status.
type DocumentReply struct {
	Status     int
	Media      string
	Body       Payload
	RetryAfter string
}

type documentCall struct {
	method, target, contentType string
	body                        io.Reader
	length                      int64
	want                        int
	media                       string
	limit                       int64
}

// Documents forwards one checked wallet request to core with the session token.
func (c *Client) Documents(ctx context.Context, access string, q DocumentRequest) (DocumentReply, error) {
	call, ok := c.documentTarget(q)
	if !ok {
		return DocumentReply{}, ErrUnavailable
	}

	return c.documentCall(ctx, access, call)
}

// UploadDocument streams a checked multipart upload to core; the browser's Content-Type carries the boundary.
func (c *Client) UploadDocument(ctx context.Context, access, contentType string, body io.Reader, length int64) (DocumentReply, error) {
	if body == nil || length <= 0 || length > MaxDocumentUpload {
		return DocumentReply{}, ErrUnavailable
	}

	base, err := url.Parse(c.endpoint)
	if err != nil {
		return DocumentReply{}, ErrUnavailable
	}

	base.Path = documentsPath
	call := documentCall{
		method: http.MethodPost, target: base.String(), contentType: contentType, body: body, length: length,
		want: http.StatusAccepted, media: "application/json", limit: maxDocumentSmall,
	}

	return c.documentCall(ctx, access, call)
}

// documentTarget builds core's request from fixed paths and checked values only.
func (c *Client) documentTarget(q DocumentRequest) (documentCall, bool) {
	base, err := url.Parse(c.endpoint)
	if err != nil {
		return documentCall{}, false
	}

	// The draft list and each draft live under their own core path; an ID is checked before it joins the path
	if q.Action == DocumentDrafts {
		base.Path = draftsPath
		return documentCall{method: http.MethodGet, target: base.String(), want: 200, media: "application/json", limit: maxDocumentJSON}, true
	}

	if q.Action == DocumentDraft {
		if !ValidDocumentID(q.DraftID) {
			return documentCall{}, false
		}

		base.Path = draftsPath + "/" + q.DraftID
		return documentCall{method: http.MethodGet, target: base.String(), want: 200, media: "application/json", limit: maxDocumentJSON}, true
	}

	base.Path = documentsPath
	if q.Action == DocumentList {
		return documentCall{method: http.MethodGet, target: base.String(), want: 200, media: "application/json", limit: maxDocumentJSON}, true
	}

	if !ValidDocumentID(q.ExtractionID) {
		return documentCall{}, false
	}

	base.Path += "/" + q.ExtractionID
	switch q.Action {
	case DocumentGet:
		return documentCall{method: http.MethodGet, target: base.String(), want: 200, media: "application/json", limit: maxDocumentJSON}, true
	case DocumentImage:
		if q.Side != "front" && q.Side != "back" {
			return documentCall{}, false
		}

		base.Path += "/images/" + q.Side
		return documentCall{method: http.MethodGet, target: base.String(), want: 200, media: "image/jpeg", limit: maxDocumentImage}, true
	case DocumentExecute:
		base.Path += "/execute"
		return documentCall{method: http.MethodPost, target: base.String(), want: 202, media: "application/json", limit: maxDocumentSmall}, true
	case DocumentDiscard:
		base.Path += "/discard"
		return documentCall{method: http.MethodPost, target: base.String(), want: 204}, true
	case DocumentConfirm:
		if len(q.Body) == 0 || len(q.Body) > maxDocumentJSON || !json.Valid(q.Body) {
			return documentCall{}, false
		}

		base.Path += "/confirm"
		return documentCall{
			method: http.MethodPost, target: base.String(), contentType: "application/json", body: bytes.NewReader(q.Body),
			length: int64(len(q.Body)), want: 200, media: "application/json", limit: maxDocumentJSON,
		}, true
	}

	return documentCall{}, false
}

func (c *Client) documentCall(ctx context.Context, access string, call documentCall) (DocumentReply, error) {
	if access == "" || len(access) > 16384 || strings.ContainsAny(access, " \t\r\n") {
		return DocumentReply{}, ErrUnavailable
	}

	req, err := http.NewRequestWithContext(ctx, call.method, call.target, call.body)
	if err != nil {
		return DocumentReply{}, ErrUnavailable
	}

	req.ContentLength = call.length
	req.Header.Set("Authorization", "Bearer "+access)
	req.Header.Set("Accept", "application/json")
	if call.media == "image/jpeg" {
		req.Header.Set("Accept", "image/jpeg")
	}
	if call.contentType != "" {
		req.Header.Set("Content-Type", call.contentType)
	}
	if id, _ := ctx.Value(requestIDKey{}).(string); requestIDPattern.MatchString(id) {
		req.Header.Set("X-Request-ID", id)
	}

	response, err := c.http.Do(req)
	if err != nil {
		if errors.Is(err, context.DeadlineExceeded) || errors.Is(ctx.Err(), context.DeadlineExceeded) {
			return DocumentReply{}, ErrTimeout
		}

		return DocumentReply{}, ErrUnavailable
	}

	defer response.Body.Close()
	switch {
	case response.StatusCode == 401 || response.StatusCode == 403:
		return DocumentReply{}, ErrDenied
	case response.StatusCode == 504:
		return DocumentReply{}, ErrTimeout
	case response.StatusCode == call.want:
		return readDocumentSuccess(ctx, response, call)
	}

	return documentFailure(response)
}

// readDocumentSuccess checks the media type and size of core's success body.
func readDocumentSuccess(ctx context.Context, response *http.Response, call documentCall) (DocumentReply, error) {
	if call.want == http.StatusNoContent {
		return DocumentReply{Status: call.want}, nil
	}

	media, _, err := mime.ParseMediaType(response.Header.Get("Content-Type"))
	if err != nil || media != call.media || response.Header.Get("Content-Encoding") != "" {
		return DocumentReply{}, ErrResponse
	}

	body, err := io.ReadAll(io.LimitReader(response.Body, call.limit+1))
	if err != nil {
		if errors.Is(err, context.DeadlineExceeded) || errors.Is(ctx.Err(), context.DeadlineExceeded) {
			return DocumentReply{}, ErrTimeout
		}

		return DocumentReply{}, ErrUnavailable
	}

	if int64(len(body)) > call.limit || len(body) == 0 || (media == "application/json" && !json.Valid(body)) {
		return DocumentReply{}, ErrResponse
	}

	return DocumentReply{Status: call.want, Media: media, Body: Payload{body: body}}, nil
}

// documentFailure passes on an allow-listed core error and maps everything else to a gateway error.
func documentFailure(response *http.Response) (DocumentReply, error) {
	code, body := errorBody(response.Body)
	status := response.StatusCode
	if status == http.StatusMethodNotAllowed || (status == http.StatusNotFound && code == "route_not_found") {
		return DocumentReply{}, ErrDocumentsOff
	}

	if !passThroughStatuses[status] || !passThroughCodes[code] {
		return DocumentReply{}, ErrUnavailable
	}

	reply := DocumentReply{Status: status, Media: "application/json", Body: Payload{body: body}}
	if retry := response.Header.Get("Retry-After"); retryAfterPattern.MatchString(retry) {
		reply.RetryAfter = retry
	}

	return reply, nil
}

// errorBody reads a small core error body and returns its code with the raw bytes; both are empty when it is not valid.
func errorBody(body io.Reader) (string, []byte) {
	var failure struct {
		Code string `json:"code"`
	}

	data, err := io.ReadAll(io.LimitReader(body, maxErrorBytes+1))
	if err != nil || len(data) > maxErrorBytes || json.Unmarshal(data, &failure) != nil {
		return "", nil
	}

	return failure.Code, data
}
