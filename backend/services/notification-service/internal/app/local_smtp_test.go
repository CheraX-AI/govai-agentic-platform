package app_test

import (
	"io"
	"net"
	"net/textproto"
	"strconv"
	"strings"
	"sync/atomic"
	"testing"
)

// localSMTP captures only synthetic fixture messages.
// It uses no credentials or external mail service.

func localSMTP(t *testing.T) (string, *atomic.Int32) {
	t.Helper()
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	accepted := &atomic.Int32{}
	done := make(chan struct{})
	go func() {
		defer close(done)
		for {
			connection, err := listener.Accept()
			if err != nil {
				return
			}
			func() {
				defer connection.Close()
				protocol := textproto.NewConn(connection)
				defer protocol.Close()
				_ = protocol.PrintfLine("220 synthetic SMTP fixture")
				for {
					line, err := protocol.ReadLine()
					if err != nil {
						return
					}
					switch {
					case strings.HasPrefix(line, "EHLO"), strings.HasPrefix(line, "HELO"):
						_ = protocol.PrintfLine("250 synthetic fixture")
					case strings.HasPrefix(line, "MAIL FROM:"), strings.HasPrefix(line, "RCPT TO:"):
						_ = protocol.PrintfLine("250 OK")
					case line == "DATA":
						_ = protocol.PrintfLine("354 send body")
						data, err := io.ReadAll(protocol.DotReader())
						if err != nil {
							return
						}
						if !strings.Contains(string(data), "To: synthetic-citizen@govai.test") ||
							!strings.Contains(string(data), "Successful sign-in") {
							_ = protocol.PrintfLine("550 wrong synthetic message")
							return
						}
						accepted.Add(1)
						_ = protocol.PrintfLine("250 accepted synthetic message")
					case line == "QUIT":
						_ = protocol.PrintfLine("221 goodbye")
						return
					default:
						_ = protocol.PrintfLine("250 OK")
					}
				}
			}()
		}
	}()
	t.Cleanup(func() { _ = listener.Close(); <-done })
	return strconv.Itoa(listener.Addr().(*net.TCPAddr).Port), accepted
}
