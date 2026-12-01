package chatcontract

import (
	"errors"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestStreamContract(t *testing.T) {
	good := "{\"v\":1,\"type\":\"text\",\"text\":\"English example €\"}\n" +
		"{\"v\":1,\"type\":\"complete\",\"reply\":{\"answer\":\"English example €\",\"sources\":[]}}\n"
	var text string
	reply, err := ReadStream(strings.NewReader(good), func(s string) error { text += s; return nil })
	if err != nil || reply.Answer != text || text != "English example €" {
		t.Fatal("valid UTF-8 stream", err)
	}
	for name, body := range map[string]string{
		"empty": "", "missing final": strings.Split(good, "\n")[0] + "\n",
		"after final": good + "{}\n", "version": strings.Replace(good, `"v":1`, `"v":2`, 1),
		"duplicate":        strings.Replace(good, `"v":1`, `"v":1,"v":1`, 1),
		"mismatch":         strings.Replace(good, `"answer":"English example €"`, `"answer":"Other"`, 1),
		"unsafe source":    `{"v":1,"type":"complete","reply":{"answer":"x","sources":[{"number":1,"title":"x","url":"javascript:bad"}]}}` + "\n",
		"unknown":          "{\"v\":1,\"type\":\"tool\",\"text\":\"x\"}\n",
		"error":            "{\"v\":1,\"type\":\"error\"}\n",
		"surrogate":        "{\"v\":1,\"type\":\"text\",\"text\":\"\\ud800\"}\n",
		"oversize":         strings.Repeat(" ", MaxStreamBytes+1),
		"extra text field": "{\"v\":1,\"type\":\"text\",\"text\":\"x\",\"sources\":[]}\n",
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := ReadStream(strings.NewReader(body), nil); err == nil {
				t.Fatal("accepted invalid stream")
			}
		})
	}
	sentinel := errors.New("downstream closed")
	if _, err := ReadStream(strings.NewReader(good), func(string) error { return sentinel }); !errors.Is(err, sentinel) {
		t.Fatal("lost downstream cancellation")
	}
}
func TestStreamWriter(t *testing.T) {
	recorder := httptest.NewRecorder()
	writer := NewStreamWriter(recorder)
	if writer.Started() {
		t.Fatal("started before validation")
	}
	if err := writer.Text("Synthetic"); err != nil {
		t.Fatal(err)
	}
	if !recorder.Flushed || recorder.Header().Get("X-Accel-Buffering") != "no" {
		t.Fatal("not flushed")
	}
	if err := writer.Complete(Reply{Answer: "Synthetic"}); err != nil {
		t.Fatal(err)
	}
	if _, err := ReadStream(strings.NewReader(recorder.Body.String()), nil); err != nil {
		t.Fatal(err)
	}
	recorder = httptest.NewRecorder()
	writer = NewStreamWriter(recorder)
	_ = writer.Text("Partial")
	writer.Fail()
	if _, err := ReadStream(strings.NewReader(recorder.Body.String()), nil); err == nil {
		t.Fatal("partial error became complete")
	}
}
