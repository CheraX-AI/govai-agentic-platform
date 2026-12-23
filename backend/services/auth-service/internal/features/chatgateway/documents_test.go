package chatgateway

import (
	"bytes"
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

const documentID = "0b6f1f64-3c3e-4d7a-9a52-6a1c2f3d4e5f"

type seenRequest struct {
	method, path, auth, cookie, csrf, contentType, accept string
	length                                                int64
	body                                                  []byte
}

// documentsServer answers every request with the given status, media type and body and records what it saw.
func documentsServer(t *testing.T, status int, media, body string, header map[string]string) (*Client, *seenRequest) {
	t.Helper()

	seen := &seenRequest{}
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		data, _ := io.ReadAll(r.Body)
		*seen = seenRequest{
			method: r.Method, path: r.URL.Path, auth: r.Header.Get("Authorization"), cookie: r.Header.Get("Cookie"),
			csrf: r.Header.Get("X-CSRF-Token"), contentType: r.Header.Get("Content-Type"), accept: r.Header.Get("Accept"),
			length: r.ContentLength, body: data,
		}
		for key, value := range header {
			w.Header().Set(key, value)
		}
		if media != "" {
			w.Header().Set("Content-Type", media)
		}

		w.WriteHeader(status)
		_, _ = io.WriteString(w, body)
	}))
	t.Cleanup(server.Close)

	return newTestClient(t, server, time.Second), seen
}

func TestDocumentActionsHitTheExactRoute(t *testing.T) {
	cases := []struct {
		request DocumentRequest
		method  string
		path    string
		status  int
		media   string
		body    string
	}{
		{DocumentRequest{Action: DocumentList}, "GET", documentsPath, 200, "application/json", `{"items":[]}`},
		{DocumentRequest{Action: DocumentGet, ExtractionID: documentID}, "GET", documentsPath + "/" + documentID, 200, "application/json", `{}`},
		{DocumentRequest{Action: DocumentImage, ExtractionID: documentID, Side: "back"}, "GET", documentsPath + "/" + documentID + "/images/back", 200, "image/jpeg", "jpeg-bytes"},
		{DocumentRequest{Action: DocumentExecute, ExtractionID: documentID}, "POST", documentsPath + "/" + documentID + "/execute", 202, "application/json", `{"status":"pending"}`},
		{DocumentRequest{Action: DocumentDiscard, ExtractionID: documentID}, "POST", documentsPath + "/" + documentID + "/discard", 204, "", ""},
		{DocumentRequest{Action: DocumentDraft, DraftID: documentID}, "GET", draftsPath + "/" + documentID, 200, "application/json", `{"status":"ready_for_review"}`},
		{DocumentRequest{Action: DocumentDrafts}, "GET", draftsPath, 200, "application/json", `{"drafts":[]}`},
	}

	for _, tc := range cases {
		client, seen := documentsServer(t, tc.status, tc.media, tc.body, nil)

		reply, err := client.Documents(context.Background(), "synthetic-access", tc.request)
		if err != nil || reply.Status != tc.status || string(reply.Body.Bytes()) != tc.body {
			t.Errorf("%s: reply = %+v, err = %v", tc.request.Action, reply, err)
		}
		if seen.method != tc.method || seen.path != tc.path || seen.auth != "Bearer synthetic-access" || seen.cookie != "" || seen.csrf != "" {
			t.Errorf("%s: upstream saw %+v", tc.request.Action, seen)
		}
	}
}

func TestDocumentConfirmForwardsTheBodyExactly(t *testing.T) {
	client, seen := documentsServer(t, 200, "application/json", `{"profile_revision":3,"saved_fields":["full_name"]}`, nil)
	body := []byte(`{"profile_revision":2,"decisions":{"full_name":{"action":"accept"}}}`)

	reply, err := client.Documents(context.Background(), "synthetic-access", DocumentRequest{Action: DocumentConfirm, ExtractionID: documentID, Body: body})
	if err != nil || reply.Status != 200 {
		t.Fatalf("reply = %+v, err = %v", reply, err)
	}
	if seen.method != "POST" || seen.path != documentsPath+"/"+documentID+"/confirm" || !bytes.Equal(seen.body, body) || seen.contentType != "application/json" {
		t.Errorf("upstream saw %+v", seen)
	}
}

func TestUploadForwardsContentTypeLengthAndBytes(t *testing.T) {
	client, seen := documentsServer(t, 202, "application/json", `{"extraction_id":"`+documentID+`","status":"stored"}`, nil)
	body := []byte("--b\r\nsynthetic multipart bytes\r\n--b--\r\n")
	contentType := "multipart/form-data; boundary=b"

	reply, err := client.UploadDocument(context.Background(), "synthetic-access", contentType, bytes.NewReader(body), int64(len(body)))
	if err != nil || reply.Status != 202 || !strings.Contains(string(reply.Body.Bytes()), "stored") {
		t.Fatalf("reply = %+v, err = %v", reply, err)
	}
	if seen.method != "POST" || seen.path != documentsPath || seen.contentType != contentType || seen.length != int64(len(body)) || !bytes.Equal(seen.body, body) {
		t.Errorf("upstream saw %+v", seen)
	}
	if seen.auth != "Bearer synthetic-access" || seen.cookie != "" || seen.csrf != "" {
		t.Errorf("credentials: %+v", seen)
	}
}

func TestUploadRejectsBadLengthsWithoutACall(t *testing.T) {
	client, seen := documentsServer(t, 202, "application/json", `{}`, nil)

	for _, length := range []int64{0, -1, MaxDocumentUpload + 1} {
		if _, err := client.UploadDocument(context.Background(), "synthetic-access", "multipart/form-data; boundary=b", strings.NewReader("x"), length); !errors.Is(err, ErrUnavailable) {
			t.Errorf("length %d: err = %v", length, err)
		}
	}
	if seen.method != "" {
		t.Error("core was called")
	}
}

func TestDocumentErrorsFromCore(t *testing.T) {
	cases := []struct {
		name   string
		status int
		body   string
		header map[string]string
		err    error
		pass   bool
		retry  string
	}{
		{"open", 409, `{"error":"x","code":"extraction_open"}`, nil, nil, true, ""},
		{"unknown code", 409, `{"error":"x","code":"something_else"}`, nil, ErrUnavailable, false, ""},
		{"route missing", 404, `{"error":"x","code":"route_not_found"}`, nil, ErrDocumentsOff, false, ""},
		{"not found", 404, `{"error":"x","code":"not_found"}`, nil, nil, true, ""},
		{"method not allowed", 405, `{"error":"x","code":"extraction_open"}`, nil, ErrDocumentsOff, false, ""},
		{"denied", 401, ``, nil, ErrDenied, false, ""},
		{"forbidden", 403, ``, nil, ErrDenied, false, ""},
		{"timeout", 504, ``, nil, ErrTimeout, false, ""},
		{"busy", 503, `{"error":"x","code":"upload_busy"}`, map[string]string{"Retry-After": "2"}, nil, true, "2"},
		{"bad retry after", 503, `{"error":"x","code":"upload_busy"}`, map[string]string{"Retry-After": "soon"}, nil, true, ""},
		{"field invalid", 422, `{"error":"x","code":"field_invalid","fields":["full_name"]}`, nil, nil, true, ""},
		{"not json", 409, `<html>`, nil, ErrUnavailable, false, ""},
		{"server error", 500, `{"error":"x","code":"extraction_open"}`, nil, ErrUnavailable, false, ""},
	}

	for _, tc := range cases {
		client, _ := documentsServer(t, tc.status, "application/json", tc.body, tc.header)

		reply, err := client.Documents(context.Background(), "synthetic-access", DocumentRequest{Action: DocumentExecute, ExtractionID: documentID})
		if !errors.Is(err, tc.err) || (tc.err == nil && err != nil) {
			t.Errorf("%s: err = %v, want %v", tc.name, err, tc.err)
			continue
		}
		if tc.pass && (reply.Status != tc.status || string(reply.Body.Bytes()) != tc.body || reply.RetryAfter != tc.retry) {
			t.Errorf("%s: reply = %+v", tc.name, reply)
		}
	}
}

func TestDocumentResponsesAreChecked(t *testing.T) {
	cases := []struct {
		name    string
		request DocumentRequest
		media   string
		body    string
	}{
		{"image with json media", DocumentRequest{Action: DocumentImage, ExtractionID: documentID, Side: "front"}, "application/json", `{}`},
		{"json with image media", DocumentRequest{Action: DocumentGet, ExtractionID: documentID}, "image/jpeg", `{}`},
		{"json over the cap", DocumentRequest{Action: DocumentList}, "application/json", `{"x":"` + strings.Repeat("a", maxDocumentJSON) + `"}`},
		{"malformed json", DocumentRequest{Action: DocumentList}, "application/json", `not json`},
		{"empty image", DocumentRequest{Action: DocumentImage, ExtractionID: documentID, Side: "front"}, "image/jpeg", ``},
	}

	for _, tc := range cases {
		client, _ := documentsServer(t, 200, tc.media, tc.body, nil)

		if _, err := client.Documents(context.Background(), "synthetic-access", tc.request); !errors.Is(err, ErrResponse) {
			t.Errorf("%s: err = %v, want ErrResponse", tc.name, err)
		}
	}
}

func TestInvalidDocumentRequestsMakeNoCall(t *testing.T) {
	client, seen := documentsServer(t, 200, "application/json", `{}`, nil)

	for _, q := range []DocumentRequest{
		{Action: DocumentGet, ExtractionID: "../../etc"},
		{Action: DocumentGet, ExtractionID: strings.ToUpper(documentID)},
		{Action: DocumentImage, ExtractionID: documentID, Side: "left"},
		{Action: DocumentConfirm, ExtractionID: documentID},
		{Action: DocumentConfirm, ExtractionID: documentID, Body: []byte("not json")},
		{Action: "delete", ExtractionID: documentID},
		{Action: DocumentDraft, DraftID: "../../profile"},
		{Action: DocumentDraft, ExtractionID: documentID},
	} {
		if _, err := client.Documents(context.Background(), "synthetic-access", q); !errors.Is(err, ErrUnavailable) {
			t.Errorf("%+v: err = %v", q, err)
		}
	}

	if _, err := client.Documents(context.Background(), "bad token", DocumentRequest{Action: DocumentList}); !errors.Is(err, ErrUnavailable) {
		t.Errorf("bad token: err = %v", err)
	}
	if seen.method != "" {
		t.Error("core was called")
	}
}
