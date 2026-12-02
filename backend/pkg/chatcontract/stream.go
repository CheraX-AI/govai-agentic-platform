package chatcontract

import (
	"bufio"
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"strings"
	"unicode/utf8"
)

// StreamMedia is opt-in. Without this exact Accept value the JSON contract remains unchanged.
const StreamMedia = "application/x-ndjson"
const MaxStreamBytes = 256 << 10
const MaxStreamEvents = 2048

// ReadStream accepts provisional plain text and exactly one validated final reply.
// No presentation or source metadata is accepted from intermediate events.
func ReadStream(r io.Reader, emit func(string) error) (Reply, error) {
	scanner := bufio.NewScanner(io.LimitReader(r, MaxStreamBytes+1))
	scanner.Buffer(make([]byte, 4096), MaxResponseBytes+1024)
	scanner.Split(func(data []byte, atEOF bool) (int, []byte, error) {
		if end := bytes.IndexByte(data, '\n'); end >= 0 {
			return end + 1, data[:end], nil
		}
		if atEOF && len(data) > 0 {
			return 0, nil, ErrResponse
		}
		return 0, nil, nil
	})
	total, count := 0, 0
	text := ""
	var final *Reply
	for scanner.Scan() {
		line := scanner.Bytes()
		total += len(line) + 1
		count++
		if total > MaxStreamBytes || count > MaxStreamEvents || !utf8.Valid(line) || !validSurrogates(line) || final != nil {
			return Reply{}, ErrResponse
		}
		object, err := fields(line, "v", "type", "text", "reply")
		if err != nil || string(object["v"]) != "1" {
			return Reply{}, ErrResponse
		}
		kind, err := strictString(object["type"])
		if err != nil {
			return Reply{}, ErrResponse
		}
		switch kind {
		case "text":
			delta, err := strictString(object["text"])
			if err != nil || delta == "" || len(object) != 3 || len(text)+len(delta) > 32768 {
				return Reply{}, ErrResponse
			}
			text += delta
			if emit != nil {
				if err := emit(delta); err != nil {
					return Reply{}, err
				}
			}
		case "complete":
			if len(object) != 3 {
				return Reply{}, ErrResponse
			}
			reply, err := DecodeReply(object["reply"])
			if err != nil || (text != "" && text != reply.Answer) {
				return Reply{}, ErrResponse
			}
			final = &reply
		default:
			// Includes the fixed error terminal. Partial text is never a successful answer.
			return Reply{}, ErrResponse
		}
	}
	if scanner.Err() != nil || final == nil {
		return Reply{}, ErrResponse
	}
	return *final, nil
}

// StreamWriter starts only when a checked event is available. Errors before the
// first event can still use the existing HTTP error responses.
type StreamWriter struct {
	writer       http.ResponseWriter
	started      bool
	text         string
	count, bytes int
}

func NewStreamWriter(w http.ResponseWriter) *StreamWriter { return &StreamWriter{writer: w} }
func (s *StreamWriter) Started() bool                     { return s.started }
func (s *StreamWriter) send(event any) error {
	data, err := json.Marshal(event)
	if err != nil {
		return ErrResponse
	}
	s.count++
	s.bytes += len(data) + 1
	if s.count > MaxStreamEvents || s.bytes > MaxStreamBytes {
		return ErrResponse
	}
	if !s.started {
		s.writer.Header().Set("Content-Type", StreamMedia+"; charset=utf-8")
		s.writer.Header().Set("Cache-Control", "no-store")
		s.writer.Header().Set("X-Accel-Buffering", "no")
		s.writer.WriteHeader(200)
		s.started = true
	}
	if _, err = s.writer.Write(append(data, '\n')); err != nil {
		return err
	}
	return http.NewResponseController(s.writer).Flush()
}
func (s *StreamWriter) Text(delta string) error {
	if delta == "" || !utf8.ValidString(delta) || len(s.text)+len(delta) > 32768 {
		return ErrResponse
	}
	s.text += delta
	return s.send(map[string]any{"v": 1, "type": "text", "text": delta})
}
func (s *StreamWriter) Complete(reply Reply) error {
	body, err := Encode(reply)
	if err != nil {
		return err
	}
	checked, err := DecodeReply(body)
	if err != nil || (s.text != "" && checked.Answer != s.text) {
		return ErrResponse
	}
	return s.send(map[string]any{"v": 1, "type": "complete", "reply": json.RawMessage(body)})
}
func (s *StreamWriter) Fail() {
	if s.started {
		_ = s.send(map[string]any{"v": 1, "type": "error"})
	}
}
func WantsStream(r *http.Request) bool {
	return strings.TrimSpace(r.Header.Get("Accept")) == StreamMedia
}
