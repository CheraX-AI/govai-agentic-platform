package httpapi

import (
	"errors"
	"io"
	"mime"
	"mime/multipart"
	"net/http"
	"time"

	"github.com/gin-gonic/gin"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

const (
	maxTextPart  = 64
	formOverhead = 64 << 10
	readWindow   = 25 * time.Second
	listBodyKey  = "items"
)

// errPartTooLarge marks an image part over its limit.
var errPartTooLarge = errors.New("image part too large")

// upload reads the multipart form into memory only (never a temp file) and stores a stored or pending extraction.
func (h *Handler) upload(c *gin.Context) {
	owner, ok := owner(c)
	if !ok {
		return
	}

	// At most two uploads are read at once
	select {
	case h.uploads <- struct{}{}:
		defer func() { <-h.uploads }()
	default:
		c.Header("Retry-After", "2")
		failWith(c, 503, "upload_busy", "Uploads are busy. Try again shortly.")
		return
	}

	// The read window stays inside the router's request budget
	controller := http.NewResponseController(c.Writer)
	_ = controller.SetReadDeadline(time.Now().Add(readWindow))
	_ = controller.SetWriteDeadline(time.Now().Add(readWindow + 5*time.Second))
	c.Request.Body = http.MaxBytesReader(c.Writer, c.Request.Body, 2*h.maxImageBytes+formOverhead)

	media, _, err := mime.ParseMediaType(c.GetHeader("Content-Type"))
	if err != nil || media != "multipart/form-data" ||
		len(c.Request.Header.Values("Content-Type")) != 1 || c.GetHeader("Content-Encoding") != "" {
		failWith(c, 400, "invalid_document", "Use multipart/form-data.")
		return
	}

	reader, err := c.Request.MultipartReader()
	if err != nil {
		failWith(c, 400, "invalid_document", "Use multipart/form-data.")
		return
	}

	form, err := h.readParts(reader)
	if err != nil {
		var tooBig *http.MaxBytesError
		if errors.As(err, &tooBig) {
			failWith(c, 413, "image_too_large", "The upload is too large.")
			return
		}

		if errors.Is(err, errPartTooLarge) {
			failWith(c, 413, "image_too_large", "The image is too large.")
			return
		}

		failWith(c, 400, "invalid_document", "The document could not be accepted.")
		return
	}

	status, err := h.service.Upload(c.Request.Context(), owner, form)
	if err != nil {
		fail(c, err)
		return
	}

	c.JSON(202, gin.H{"extraction_id": status.ID, "status": status.Status})
}

// readParts reads the five allowed parts, each once, within its limit.
func (h *Handler) readParts(reader *multipart.Reader) (profile.UploadRequest, error) {
	var req profile.UploadRequest
	seen := map[string]bool{}

	for {
		part, err := reader.NextPart()
		if errors.Is(err, io.EOF) {
			return req, nil
		}
		if err != nil {
			return profile.UploadRequest{}, err
		}

		name := part.FormName()
		limit := h.maxImageBytes
		if name == "document_type" || name == "consent" || name == "execute" {
			limit = maxTextPart
		} else if name != "front" && name != "back" {
			return profile.UploadRequest{}, profile.ErrInvalidDocument
		}

		if seen[name] {
			return profile.UploadRequest{}, profile.ErrInvalidDocument
		}
		seen[name] = true

		data, err := io.ReadAll(io.LimitReader(part, limit+1))
		if err != nil {
			return profile.UploadRequest{}, err
		}
		if int64(len(data)) > limit {
			if name == "front" || name == "back" {
				return profile.UploadRequest{}, errPartTooLarge
			}

			return profile.UploadRequest{}, profile.ErrInvalidDocument
		}

		switch name {
		case "document_type":
			req.DocumentType = string(data)
		case "consent":
			req.Consent = string(data)
		case "execute":
			switch string(data) {
			case "true":
				req.StoreOnly = false
			case "false":
				req.StoreOnly = true
			default:
				return profile.UploadRequest{}, profile.ErrInvalidDocument
			}
		case "front":
			req.Front = data
		case "back":
			req.Back = data
		}
	}
}

func (h *Handler) list(c *gin.Context) {
	owner, ok := owner(c)
	if !ok {
		return
	}

	statuses, err := h.service.List(c.Request.Context(), owner)
	if err != nil {
		fail(c, err)
		return
	}

	items := make([]gin.H, 0, len(statuses))
	for _, status := range statuses {
		items = append(items, statusBody(status))
	}

	c.JSON(200, gin.H{listBodyKey: items, "consent_version": h.service.ConsentVersion()})
}

func (h *Handler) status(c *gin.Context) {
	owner, ok := owner(c)
	if !ok {
		return
	}

	review, err := h.service.Review(c.Request.Context(), owner, c.Param("id"))
	if err != nil {
		fail(c, err)
		return
	}

	c.JSON(200, reviewBody(review))
}

func (h *Handler) image(c *gin.Context) {
	owner, ok := owner(c)
	if !ok {
		return
	}

	data, err := h.service.Image(c.Request.Context(), owner, c.Param("id"), c.Param("side"))
	if err != nil {
		fail(c, err)
		return
	}

	c.Header("Cache-Control", "no-store")
	c.Header("Content-Disposition", "inline")
	c.Header("X-Content-Type-Options", "nosniff")
	c.Data(200, "image/jpeg", data)
}

func (h *Handler) discard(c *gin.Context) {
	owner, ok := owner(c)
	if !ok {
		return
	}

	if err := h.service.Discard(c.Request.Context(), owner, c.Param("id")); err != nil {
		fail(c, err)
		return
	}

	c.Status(204)
}

func (h *Handler) execute(c *gin.Context) {
	owner, ok := owner(c)
	if !ok {
		return
	}

	status, err := h.service.Execute(c.Request.Context(), owner, c.Param("id"))
	if err != nil {
		fail(c, err)
		return
	}

	c.JSON(202, gin.H{"extraction_id": status.ID, "status": status.Status})
}
