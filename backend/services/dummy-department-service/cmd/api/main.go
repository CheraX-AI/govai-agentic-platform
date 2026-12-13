package main

import (
	"log"
	"net/http"
	"os"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/dummy-department-service/internal/httpapi"
)

func main() {
	addr := os.Getenv("DUMMY_DEPARTMENT_ADDR")
	if addr == "" {
		addr = "127.0.0.1:5004"
	}

	server := &http.Server{
		Addr:              addr,
		Handler:           httpapi.New(),
		ReadHeaderTimeout: 5 * time.Second,
		WriteTimeout:      10 * time.Second,
		IdleTimeout:       30 * time.Second,
	}

	log.Printf("Dummy department service listening on %s", addr)
	log.Fatal(server.ListenAndServe())
}
